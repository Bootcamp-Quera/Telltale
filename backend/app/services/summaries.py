"""Case summary prompt builder, generation, review, and outdated detection (AI-2..AI-8, OBS-1)."""

from collections.abc import Sequence
from datetime import datetime, timezone
import json
import logging
import re
import time
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.db.session import SessionFactory
from app.models import Case, CaseSummary, LlmCall, Message, User
from app.models.enums import LlmCallStatus, LlmPurpose, MessageStatus, SenderType, SummaryStatus
from app.schemas.summary import SummaryApprove, SummaryRead
from app.services.assistant import elapsed_ms, log_llm_call
from app.services.llm import (
    COLOR_DETAIL_PATTERN,
    ChatMessage,
    LLMError,
    LLMProvider,
    count_messages_tokens,
    count_text_tokens,
    get_llm_provider,
)

logger = logging.getLogger(__name__)

SUMMARY_MAX_INPUT_TOKENS = 180

SUMMARY_SYSTEM_PROMPT = (
    "Summarize this case chat in Persian: item details, unclear points, "
    "and suggested next question. Keep early details and latest corrections."
)

_EPOCH = datetime.min.replace(tzinfo=timezone.utc)
_CHAT_SENDERS = (SenderType.PASSENGER, SenderType.ASSISTANT, SenderType.AGENT)
_OUTDATING_SENDERS = (SenderType.PASSENGER, SenderType.AGENT)
_DEFAULT_UNCLEAR_POINTS = "مورد نامشخصی ثبت نشده است."
_DEFAULT_SUGGESTED_QUESTION = "لطفاً جزئیات بیشتری درباره وسیله بفرمایید."

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "item_details": (
        "جزئیات وسیله",
        "جزییات وسیله",
        "مشخصات وسیله",
        "جزئیات",
        "item details",
        "item_details",
    ),
    "unclear_points": (
        "نکات نامشخص",
        "موارد نامشخص",
        "بخش‌های نامشخص",
        "بخش های نامشخص",
        "ابهامات",
        "unclear points",
        "unclear_points",
    ),
    "suggested_question": (
        "سؤال پیشنهادی بعدی",
        "سوال پیشنهادی بعدی",
        "سؤال پیشنهادی",
        "سوال پیشنهادی",
        "پیشنهاد سؤال بعدی",
        "پیشنهاد سوال بعدی",
        "suggested next question",
        "suggested question",
        "suggested_question",
    ),
}

_LABEL_LOOKUP: dict[str, str] = {
    alias.casefold(): field
    for field, aliases in _SECTION_ALIASES.items()
    for alias in aliases
}
_LIST_PREFIX_RE = re.compile(r"^(?:[-*•]+|\d+[.)])\s*")
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟。\n])\s+|،\s*")
_EXPLICIT_CORRECTION_RE = re.compile(
    r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:"
    r"correct(?:ion|ed)?|actually|sorry|mistake|wrong|meant|update[ds]?|instead|rather|"
    r"اصلاح|تغییر|اشتباه|ببخشید|عذر|پوزش|راستی|منظورم|یادم\s+(?:اومد|آمد|افتاد)|"
    r"عوض|برعکس|در\s*واقع|البته"
    r")(?![a-zA-Z0-9])",
    re.IGNORECASE,
)
_COLOR_MENTION_RE = re.compile(
    r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:رنگ\S*|colou?r\S*)(?![a-zA-Z0-9])",
    re.IGNORECASE,
)
_NEGATION_CUE_RE = re.compile(
    r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:not|نه|نیست|نبود)(?![a-zA-Z0-9])",
    re.IGNORECASE,
)


def _normalize_utc(dt: datetime) -> datetime:
    """Ensure datetimes are timezone-aware in UTC for chronological sorting."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _normalize_text(text: str) -> str:
    """Collapse redundant whitespace while preserving words, ZWNJ, and punctuation."""
    return " ".join(text.split())


def _to_chat_message(msg: Message) -> ChatMessage:
    """Map a domain Message to an LLM ChatMessage role."""
    role = "user" if msg.sender_type == SenderType.PASSENGER else "assistant"
    return ChatMessage(role, msg.body)


def _tokenize_spans(text: str) -> list[tuple[int, int, int]]:
    """Split text into (start, end, token_cost) spans matching AI-4 token counting."""
    spans: list[tuple[int, int, int]] = []
    word_start: int | None = None
    for idx, ch in enumerate(text):
        if ch.isspace():
            if word_start is not None:
                word_len = idx - word_start
                spans.append((word_start, idx, (word_len + 3) // 4))
                word_start = None
        elif unicodedata.category(ch).startswith("P"):
            if word_start is not None:
                word_len = idx - word_start
                spans.append((word_start, idx, (word_len + 3) // 4))
                word_start = None
            spans.append((idx, idx + 1, 1))
        elif word_start is None:
            word_start = idx
    if word_start is not None:
        word_len = len(text) - word_start
        spans.append((word_start, len(text), (word_len + 3) // 4))
    return spans


def _take_head_tokens(text: str, limit: int) -> str:
    """Return a prefix of text whose AI-4 token count is at most limit."""
    if limit <= 0 or not text:
        return ""
    spans = _tokenize_spans(text)
    if not spans:
        return ""
    used = 0
    last_end: int | None = None
    for start, end, cost in spans:
        if used == 0 and cost > limit:
            return text[start : start + limit * 4]
        if used + cost > limit:
            break
        used += cost
        last_end = end
    if last_end is None:
        return ""
    return text[spans[0][0] : last_end]


def _take_tail_tokens(text: str, limit: int) -> str:
    """Return a suffix of text whose AI-4 token count is at most limit."""
    if limit <= 0 or not text:
        return ""
    spans = _tokenize_spans(text)
    if not spans:
        return ""
    used = 0
    first_start: int | None = None
    for start, end, cost in reversed(spans):
        if used == 0 and cost > limit:
            return text[end - limit * 4 : end]
        if used + cost > limit:
            break
        used += cost
        first_start = start
    if first_start is None:
        return ""
    return text[first_start : spans[-1][1]]


def _trim_both_ends(text: str, limit: int, *, head_ratio: float = 0.5) -> str:
    """Keep both head and tail of an oversized single turn within limit tokens."""
    if limit <= 0 or not text:
        return ""
    if count_text_tokens(text) <= limit:
        return text
    if limit == 1:
        return _take_head_tokens(text, 1)
    head_budget = max(1, min(limit - 1, round(limit * head_ratio)))
    tail_budget = limit - head_budget
    parts = [
        part
        for part in (_take_head_tokens(text, head_budget), _take_tail_tokens(text, tail_budget))
        if part
    ]
    return "\n".join(parts)


def _correction_priority(text: str) -> int:
    """Score how strongly a text expresses a correction or color update (0..3)."""
    has_explicit = bool(_EXPLICIT_CORRECTION_RE.search(text))
    has_color = bool(_COLOR_MENTION_RE.search(text) or COLOR_DETAIL_PATTERN.search(text))
    has_negation = bool(_NEGATION_CUE_RE.search(text))
    if has_color and (has_explicit or has_negation):
        return 3
    if has_explicit or has_color:
        return 2
    if has_negation:
        return 1
    return 0


def _has_correction_or_color(text: str) -> bool:
    """Return True when a turn mentions a color or an explicit correction/update cue."""
    return _correction_priority(text) > 0


def _extract_correction_clauses(text: str, limit: int) -> str:
    """Keep the newest correction/color clauses from an oversized turn within limit tokens."""
    if limit <= 0 or not text:
        return ""
    if count_text_tokens(text) <= limit:
        return text

    clauses = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]
    matching = [
        (idx, clause, _correction_priority(clause))
        for idx, clause in enumerate(clauses)
        if _has_correction_or_color(clause)
    ]
    if not matching:
        return _trim_both_ends(text, limit, head_ratio=0.5)

    matching.sort(key=lambda item: (item[2], item[0]), reverse=True)
    chosen: list[tuple[int, str]] = []
    used = 0
    for idx, clause, _ in matching:
        cost = count_text_tokens(clause)
        if not chosen and cost > limit:
            return _take_tail_tokens(clause, limit)
        if used + cost > limit:
            continue
        chosen.append((idx, clause))
        used += cost

    if not chosen:
        return _trim_both_ends(text, limit, head_ratio=0.5)

    chosen.sort(key=lambda item: item[0])
    return " ".join(clause for _, clause in chosen)


def _trim_single_turn_preserving_cues(text: str, limit: int) -> str:
    """Keep head, any middle correction/color clause, and tail of a single long turn."""
    if limit <= 0 or not text:
        return ""
    if count_text_tokens(text) <= limit:
        return text
    if limit < 3:
        return _trim_both_ends(text, limit, head_ratio=0.5)

    clauses = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]
    middle_matching = [
        (idx, clause, _correction_priority(clause))
        for idx, clause in enumerate(clauses[1:-1])
        if _has_correction_or_color(clause)
    ]
    if not middle_matching:
        return _trim_both_ends(text, limit, head_ratio=0.5)

    _, mid_text, _ = max(middle_matching, key=lambda item: (item[2], item[0]))
    mid_budget = min(count_text_tokens(mid_text), max(1, limit // 3))
    mid_part = _take_tail_tokens(mid_text, mid_budget)
    remaining = limit - count_text_tokens(mid_part)
    if remaining <= 0:
        return _take_tail_tokens(mid_text, limit)
    if remaining == 1:
        return "\n".join(part for part in (_take_head_tokens(text, 1), mid_part) if part)

    head_budget = max(1, remaining // 2)
    tail_budget = remaining - head_budget
    parts = [
        _take_head_tokens(text, head_budget),
        mid_part,
        _take_tail_tokens(text, tail_budget),
    ]
    return "\n".join(part for part in parts if part)


def _allocate_anchor_budgets(
    costs: Sequence[int],
    anchors: Sequence[int],
    text_budget: int,
) -> dict[int, int]:
    """Distribute text_budget across required anchor turns without dropping key anchors."""
    if text_budget <= 0 or not anchors:
        return {}

    ordered = list(anchors)
    if len(ordered) > text_budget:
        # Keep the earliest turn and newest correction turn before the generic tail.
        ordered = ordered[:text_budget]

    budgets = {idx: 0 for idx in ordered}
    remaining = text_budget
    base = max(1, text_budget // len(ordered))
    for idx in ordered:
        grant = min(costs[idx], base, remaining)
        budgets[idx] = grant
        remaining -= grant

    while remaining > 0:
        progressed = False
        for idx in ordered:
            need = costs[idx] - budgets[idx]
            if need > 0 and remaining > 0:
                budgets[idx] += 1
                remaining -= 1
                progressed = True
        if not progressed:
            break
    return budgets


def _compact_turns_within_budget(turns: Sequence[str], text_budget: int) -> str:
    """Select and trim turns so early details, middle corrections, and latest turns fit text_budget."""
    if text_budget <= 0 or not turns:
        return ""

    costs = [count_text_tokens(turn) for turn in turns]
    if sum(costs) <= text_budget:
        return "\n".join(turns)

    if len(turns) == 1:
        return _trim_single_turn_preserving_cues(turns[0], text_budget)

    last_idx = len(turns) - 1
    scored_corrections = [
        (idx, _correction_priority(turns[idx]))
        for idx in range(1, last_idx)
    ]
    ranked_corrections = [
        idx
        for idx, score in sorted(
            ((idx, score) for idx, score in scored_corrections if score > 0),
            key=lambda item: (item[1], item[0]),
            reverse=True,
        )
    ]
    correction_set = set(ranked_corrections)
    required: list[int] = [0]
    if ranked_corrections:
        required.append(ranked_corrections[0])
    required.append(last_idx)

    required_cost = sum(costs[idx] for idx in required)
    if required_cost > text_budget:
        budgets = _allocate_anchor_budgets(costs, required, text_budget)
        parts: list[str] = []
        for idx in sorted(required):
            budget = budgets.get(idx, 0)
            if budget <= 0:
                continue
            if costs[idx] <= budget:
                parts.append(turns[idx])
            elif idx in correction_set:
                parts.append(_extract_correction_clauses(turns[idx], budget))
            elif idx == 0:
                parts.append(_trim_both_ends(turns[idx], budget, head_ratio=0.7))
            else:
                parts.append(_trim_both_ends(turns[idx], budget, head_ratio=0.3))
        return "\n".join(part for part in parts if part)

    selected: set[int] = set(required)
    remaining = text_budget - required_cost

    # Preserve any additional middle correction/color turns (highest priority / newest first).
    for idx in ranked_corrections[1:]:
        if costs[idx] <= remaining:
            selected.add(idx)
            remaining -= costs[idx]

    head_tokens = costs[0]
    tail_tokens = costs[last_idx]
    left = 1
    right = last_idx - 1
    while left <= right and remaining > 0:
        if left in selected:
            left += 1
            continue
        if right in selected:
            right -= 1
            continue
        if head_tokens <= tail_tokens:
            if costs[left] <= remaining:
                selected.add(left)
                head_tokens += costs[left]
                remaining -= costs[left]
            left += 1
        else:
            if costs[right] <= remaining:
                selected.add(right)
                tail_tokens += costs[right]
                remaining -= costs[right]
            right -= 1

    return "\n".join(turns[idx] for idx in sorted(selected))


def build_summary_prompt(
    messages: Sequence[Message],
    *,
    case_id: int | None = None,
    max_tokens: int = SUMMARY_MAX_INPUT_TOKENS,
) -> list[ChatMessage]:
    """Build a single-case summary prompt strictly within max_tokens (180 by default)."""
    system_msg = ChatMessage("system", SUMMARY_SYSTEM_PROMPT)
    if max_tokens < count_messages_tokens([system_msg]):
        raise ValueError("max_tokens is smaller than the summary system prompt overhead")

    seen_case_ids: set[int] = set()
    eligible: list[tuple[int, Message]] = []
    for index, msg in enumerate(messages):
        if msg.case_id is not None:
            if case_id is not None and msg.case_id != case_id:
                raise ValueError("Cannot mix messages from another case into the summary prompt")
            seen_case_ids.add(msg.case_id)
        if len(seen_case_ids) > 1:
            raise ValueError("Cannot mix messages from multiple cases into the summary prompt")
        if msg.status != MessageStatus.COMPLETE:
            continue
        if msg.sender_type not in _CHAT_SENDERS:
            continue
        if not msg.body or not msg.body.strip():
            continue
        eligible.append((index, msg))

    eligible.sort(
        key=lambda pair: (
            pair[1].id is None,
            pair[1].id or 0,
            pair[1].created_at is None,
            _normalize_utc(pair[1].created_at) if pair[1].created_at is not None else _EPOCH,
            pair[0],
        )
    )
    ordered = [msg for _, msg in eligible]
    if not ordered:
        return [system_msg]

    # 1. Keep the full conversation when it fits inside the 180-token ceiling.
    full_prompt = [system_msg, *(_to_chat_message(msg) for msg in ordered)]
    if count_messages_tokens(full_prompt) <= max_tokens:
        return full_prompt

    # 2. Drop repetitive assistant follow-ups first while keeping passenger/agent turns.
    human_turns = [msg for msg in ordered if msg.sender_type != SenderType.ASSISTANT]
    if human_turns and len(human_turns) < len(ordered):
        human_prompt = [system_msg, *(_to_chat_message(msg) for msg in human_turns)]
        if count_messages_tokens(human_prompt) <= max_tokens:
            return human_prompt

    # 3. Try keeping all passenger + agent turns in a single condensed user message.
    fixed_tokens = count_messages_tokens([system_msg, ChatMessage("user", "")])
    text_budget = max_tokens - fixed_tokens
    if human_turns:
        has_agent = any(msg.sender_type == SenderType.AGENT for msg in human_turns)
        has_passenger = any(msg.sender_type == SenderType.PASSENGER for msg in human_turns)
        if has_agent and has_passenger:
            labeled_lines = [
                f"{'Passenger' if msg.sender_type == SenderType.PASSENGER else 'Agent'}: {_normalize_text(msg.body)}"
                for msg in human_turns
            ]
            labeled_text = "\n".join(labeled_lines)
            if count_text_tokens(labeled_text) <= text_budget:
                return [system_msg, ChatMessage("user", labeled_text)]

    # 4. Prioritize passenger statements, preserving early details and latest corrections.
    passenger_turns = [_normalize_text(msg.body) for msg in ordered if msg.sender_type == SenderType.PASSENGER]
    if passenger_turns:
        priority_turns = passenger_turns
    elif human_turns:
        priority_turns = [_normalize_text(msg.body) for msg in human_turns]
    else:
        priority_turns = [_normalize_text(msg.body) for msg in ordered]

    compacted = _compact_turns_within_budget(priority_turns, text_budget)
    if not compacted:
        return [system_msg]

    prompt = [system_msg, ChatMessage("user", compacted)]
    if count_messages_tokens(prompt) > max_tokens:
        safe_text = _take_head_tokens(compacted, max(0, text_budget))
        return [system_msg, ChatMessage("user", safe_text)] if safe_text else [system_msg]
    return prompt


def _clean_heading(raw_heading: str) -> str:
    """Normalize markdown/list formatting around a section label before matching."""
    stripped = _LIST_PREFIX_RE.sub("", raw_heading.strip())
    return stripped.strip("*_#` \t").casefold()


def _parse_json_summary(cleaned: str) -> dict[str, str] | None:
    """Extract summary fields if the model returned a JSON object."""
    candidate = _CODE_FENCE_RE.sub("", cleaned).strip()
    if not candidate.startswith("{"):
        return None
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    parsed: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or value is None:
            continue
        field = _LABEL_LOOKUP.get(_clean_heading(key))
        text = str(value).strip()
        if field and text:
            parsed[field] = text
    return parsed or None


def _split_labeled_line(line: str) -> tuple[str | None, str]:
    """Return (field_name, remainder) if line starts with a recognized section heading."""
    for sep in (":", "："):
        if sep not in line:
            continue
        left, right = line.split(sep, 1)
        field = _LABEL_LOOKUP.get(_clean_heading(left))
        if field is not None:
            return field, right.lstrip("*_ \t")
    return None, line


def parse_summary_output(raw_text: str) -> tuple[str, str, str]:
    """Parse model output into (item_details, unclear_points, suggested_question)."""
    cleaned = raw_text.strip()
    if not cleaned:
        raise LLMError("Model returned an empty summary")

    sections = _parse_json_summary(cleaned)
    if sections is None:
        sections = {}
        buffers: dict[str, list[str]] = {}
        current_field: str | None = None
        unlabeled: list[str] = []
        for raw_line in cleaned.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            field, value = _split_labeled_line(line)
            if field is not None:
                current_field = field
                buffers.setdefault(field, [])
                if value:
                    buffers[field].append(value)
            elif current_field is not None:
                buffers[current_field].append(line)
            else:
                unlabeled.append(line)

        for field, lines in buffers.items():
            joined = "\n".join(lines).strip()
            if joined:
                sections[field] = joined

        if not sections and unlabeled:
            if len(unlabeled) >= 3:
                sections["item_details"] = unlabeled[0]
                sections["unclear_points"] = unlabeled[1]
                sections["suggested_question"] = "\n".join(unlabeled[2:])
            elif len(unlabeled) == 2:
                sections["item_details"] = unlabeled[0]
                if unlabeled[1].endswith(("?", "؟")):
                    sections["suggested_question"] = unlabeled[1]
                else:
                    sections["unclear_points"] = unlabeled[1]
            else:
                sections["item_details"] = unlabeled[0]

    item_details = sections.get("item_details") or cleaned
    unclear_points = sections.get("unclear_points") or _DEFAULT_UNCLEAR_POINTS
    suggested_question = sections.get("suggested_question") or _DEFAULT_SUGGESTED_QUESTION
    return item_details, unclear_points, suggested_question


async def _latest_outdating_message_id(session: AsyncSession, case_id: int) -> int | None:
    """Return the latest complete passenger or agent message ID for outdated checks (AI-5)."""
    return await session.scalar(
        select(func.max(Message.id)).where(
            Message.case_id == case_id,
            Message.status == MessageStatus.COMPLETE,
            Message.sender_type.in_(_OUTDATING_SENDERS),
        )
    )


def _to_summary_read(summary: CaseSummary, latest_message_id: int | None) -> SummaryRead:
    """Build SummaryRead with computed AI-5 outdated status."""
    is_outdated = latest_message_id is not None and latest_message_id > summary.last_message_id
    return SummaryRead.model_validate(summary).model_copy(
        update={
            "latest_message_id": latest_message_id,
            "is_outdated": is_outdated,
        }
    )


async def _lock_case_and_summary(
    session: AsyncSession,
    case_id: int,
    summary_id: int,
) -> tuple[Case, CaseSummary]:
    """Lock the parent case first, then the requested summary belonging to that case."""
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if case is None:
        raise NotFoundError("Case not found")
    summary = await session.scalar(
        select(CaseSummary)
        .where(CaseSummary.id == summary_id, CaseSummary.case_id == case_id)
        .with_for_update()
    )
    if summary is None:
        raise NotFoundError("Summary not found")
    return case, summary


async def get_latest_summary(session: AsyncSession, case_id: int) -> SummaryRead | None:
    """Return the latest summary for a case, or None when none has been generated yet."""
    case = await session.get(Case, case_id)
    if case is None:
        raise NotFoundError("Case not found")
    summary = await session.scalar(
        select(CaseSummary)
        .where(CaseSummary.case_id == case_id)
        .order_by(CaseSummary.id.desc())
        .limit(1)
    )
    if summary is None:
        return None
    latest_message_id = await _latest_outdating_message_id(session, case_id)
    return _to_summary_read(summary, latest_message_id)


async def generate_summary(
    agent: User,
    case_id: int,
    *,
    provider: LLMProvider | None = None,
) -> SummaryRead:
    """Generate a single-case summary without holding a DB session during the model call."""
    # Step 1: Validate case, load chat text only, persist PENDING row, and close session.
    async with SessionFactory() as session:
        case = await session.get(Case, case_id)
        if case is None:
            raise NotFoundError("Case not found")
        messages = list(
            await session.scalars(
                select(Message)
                .where(
                    Message.case_id == case_id,
                    Message.status == MessageStatus.COMPLETE,
                    Message.sender_type.in_(_CHAT_SENDERS),
                )
                .order_by(Message.id)
            )
        )
        eligible = [msg for msg in messages if msg.body and msg.body.strip()]
        if not eligible:
            raise ConflictError("Case has no chat messages to summarize")

        human_ids = [msg.id for msg in eligible if msg.sender_type in _OUTDATING_SENDERS]
        last_message_id = human_ids[-1] if human_ids else eligible[-1].id
        prompt = build_summary_prompt(eligible, case_id=case_id)
        estimated_input_tokens = count_messages_tokens(prompt)

        summary = CaseSummary(
            case_id=case_id,
            requested_by_id=agent.id,
            last_message_id=last_message_id,
            status=SummaryStatus.PENDING,
        )
        session.add(summary)
        await session.commit()
        summary_id = summary.id

    # Step 2: Run the model outside any database session/transaction.
    active_provider = provider if provider is not None else get_llm_provider()
    started_perf = time.perf_counter()
    parsed: tuple[str, str, str] | None = None
    try:
        result = await active_provider.complete(prompt)
        parsed = parse_summary_output(result.text)
        call_status = LlmCallStatus.COMPLETE
        input_tokens = result.input_tokens
        output_tokens = result.output_tokens
    except LLMError:
        call_status = LlmCallStatus.FAILED
        input_tokens = estimated_input_tokens
        output_tokens = 0
    total_ms = elapsed_ms(started_perf)

    # Step 3: Lock summary, apply result only if still PENDING (AI-6), and log usage (OBS-1).
    async with SessionFactory() as session:
        case, summary = await _lock_case_and_summary(session, case_id, summary_id)
        if summary.status == SummaryStatus.PENDING:
            if parsed is not None:
                summary.item_details, summary.unclear_points, summary.suggested_question = parsed
                summary.status = SummaryStatus.READY
            else:
                summary.status = SummaryStatus.FAILED
            case.updated_at = datetime.now(timezone.utc)

        session.add(
            LlmCall(
                case_id=case_id,
                purpose=LlmPurpose.SUMMARY,
                status=call_status,
                first_chunk_ms=None,
                total_ms=total_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        )
        await session.commit()
        request_count = (
            await session.scalar(select(func.count(LlmCall.id)).where(LlmCall.case_id == case_id))
            or 0
        )
        latest_message_id = await _latest_outdating_message_id(session, case_id)

    log_llm_call(
        case_id=case_id,
        purpose=LlmPurpose.SUMMARY,
        status=call_status,
        first_chunk_ms=None,
        total_ms=total_ms,
        request_count=request_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        target_logger=logger,
    )
    return _to_summary_read(summary, latest_message_id)


async def approve_summary(
    session: AsyncSession,
    agent: User,
    case_id: int,
    summary_id: int,
    body: SummaryApprove,
) -> SummaryRead:
    """Save agent edits and approve a non-outdated summary (AI-5, AI-6)."""
    del agent
    case, summary = await _lock_case_and_summary(session, case_id, summary_id)
    latest_message_id = await _latest_outdating_message_id(session, case_id)
    is_outdated = latest_message_id is not None and latest_message_id > summary.last_message_id
    if summary.status == SummaryStatus.FAILED:
        raise ConflictError("Failed summary cannot be approved")
    if summary.status == SummaryStatus.REJECTED:
        raise ConflictError("Rejected summary cannot be approved")
    if is_outdated:
        raise ConflictError("Summary is outdated; generate a new summary")

    summary.item_details = body.item_details
    summary.unclear_points = body.unclear_points
    summary.suggested_question = body.suggested_question
    summary.status = SummaryStatus.APPROVED
    case.updated_at = datetime.now(timezone.utc)
    await session.commit()
    return _to_summary_read(summary, latest_message_id)


async def reject_summary(
    session: AsyncSession,
    agent: User,
    case_id: int,
    summary_id: int,
) -> SummaryRead:
    """Reject a generated or pending summary (AI-6)."""
    del agent
    case, summary = await _lock_case_and_summary(session, case_id, summary_id)
    latest_message_id = await _latest_outdating_message_id(session, case_id)
    if summary.status == SummaryStatus.FAILED:
        raise ConflictError("Failed summary cannot be rejected")
    if summary.status == SummaryStatus.REJECTED:
        raise ConflictError("Summary is already rejected")

    summary.status = SummaryStatus.REJECTED
    case.updated_at = datetime.now(timezone.utc)
    await session.commit()
    return _to_summary_read(summary, latest_message_id)
