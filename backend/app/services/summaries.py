"""Case summary prompt builder within the 180-token budget (AI-3, AI-4, AI-7)."""

from collections.abc import Sequence
from datetime import datetime, timezone
import unicodedata

from app.models import Message
from app.models.enums import MessageStatus, SenderType
from app.services.llm import ChatMessage, count_messages_tokens, count_text_tokens

SUMMARY_MAX_INPUT_TOKENS = 180

SUMMARY_SYSTEM_PROMPT = (
    "Summarize this case chat in Persian: item details, unclear points, "
    "and suggested next question. Keep early details and latest corrections."
)

_EPOCH = datetime.min.replace(tzinfo=timezone.utc)
_CHAT_SENDERS = (SenderType.PASSENGER, SenderType.ASSISTANT, SenderType.AGENT)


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


def _compact_turns_within_budget(turns: Sequence[str], text_budget: int) -> str:
    """Select and trim turns so early details and latest corrections stay within text_budget."""
    if text_budget <= 0 or not turns:
        return ""

    costs = [count_text_tokens(turn) for turn in turns]
    if sum(costs) <= text_budget:
        return "\n".join(turns)

    if len(turns) == 1:
        return _trim_both_ends(turns[0], text_budget, head_ratio=0.5)

    first_cost = costs[0]
    last_cost = costs[-1]
    if first_cost + last_cost > text_budget:
        half = text_budget // 2
        if first_cost <= half:
            first_budget = first_cost
            last_budget = text_budget - first_budget
        elif last_cost <= text_budget - half:
            last_budget = last_cost
            first_budget = text_budget - last_budget
        else:
            first_budget = half
            last_budget = text_budget - first_budget

        first_part = _trim_both_ends(turns[0], first_budget, head_ratio=0.7)
        last_part = _trim_both_ends(turns[-1], last_budget, head_ratio=0.3)
        return "\n".join(part for part in (first_part, last_part) if part)

    selected: set[int] = {0, len(turns) - 1}
    head_tokens = first_cost
    tail_tokens = last_cost
    remaining = text_budget - first_cost - last_cost
    left = 1
    right = len(turns) - 2
    while left <= right and remaining > 0:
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
