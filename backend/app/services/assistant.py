"""Assistant streaming and crash recovery. Only complete output is committed as a complete response."""
import asyncio
import logging
import time
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionFactory
from app.models import Case, LlmCall, Message, Trip
from app.models.enums import CaseStatus, LlmCallStatus, LlmPurpose, MessageStatus, SenderType
from app.services.events import sse
from app.services.llm import (
    ChatMessage,
    StreamEnd,
    TextChunk,
    count_messages_tokens,
    count_text_tokens,
    get_llm_provider,
)

logger = logging.getLogger(__name__)

STALE_STREAM_TIMEOUT_SECONDS = 60
STREAM_HEARTBEAT_INTERVAL_SECONDS = 10

ASSISTANT_SYSTEM_PROMPT = (
    "You are Telltale's lost-and-found assistant helping a passenger describe a lost item.\n"
    "Rules:\n"
    "1. Reply in polite, concise Persian.\n"
    "2. Use only this case's chat messages. Never invent facts or mention driver reports, "
    "internal notes, private marks, or other cases.\n"
    "3. Review all prior passenger messages including the initial report and corrections; "
    "never ask again about details already provided.\n"
    "4. Ask only for missing identifying details such as color, brand or model, size or material, "
    "distinctive marks or contents, or location in the car, in 1 or 2 short questions."
)


def build_assistant_prompt(
    messages: Sequence[Message],
    *,
    case_id: int | None = None,
) -> list[ChatMessage]:
    """Build the AI-1 chat prompt strictly from complete passenger/assistant chat messages of one case."""
    seen_case_ids: set[int] = set()
    eligible: list[tuple[int, Message]] = []
    for index, msg in enumerate(messages):
        if msg.case_id is not None:
            if case_id is not None and msg.case_id != case_id:
                raise ValueError("Cannot mix messages from another case into the assistant prompt")
            seen_case_ids.add(msg.case_id)
        if len(seen_case_ids) > 1:
            raise ValueError("Cannot mix messages from multiple cases into the assistant prompt")
        if msg.status != MessageStatus.COMPLETE:
            continue
        if msg.sender_type not in (SenderType.PASSENGER, SenderType.ASSISTANT):
            continue
        if not msg.body or not msg.body.strip():
            continue
        eligible.append((index, msg))

    eligible.sort(key=lambda pair: (pair[1].id is None, pair[1].id or 0, pair[0]))

    prompt = [ChatMessage("system", ASSISTANT_SYSTEM_PROMPT)]
    prompt.extend(
        ChatMessage(
            "user" if msg.sender_type == SenderType.PASSENGER else "assistant",
            msg.body,
        )
        for _, msg in eligible
    )
    return prompt


def elapsed_ms(started_perf: float) -> int:
    """Return non-negative elapsed milliseconds since started_perf."""
    return max(0, int((time.perf_counter() - started_perf) * 1000))


_elapsed_ms = elapsed_ms


def log_llm_call(
    *,
    case_id: int,
    purpose: LlmPurpose,
    status: LlmCallStatus,
    first_chunk_ms: int | None,
    total_ms: int,
    request_count: int,
    input_tokens: int,
    output_tokens: int,
    target_logger: logging.Logger | None = None,
) -> None:
    """Emit structured observability log for an LLM call without secrets or message text."""
    active_logger = target_logger if target_logger is not None else logger
    level = logging.ERROR if status == LlmCallStatus.FAILED else logging.INFO
    active_logger.log(
        level,
        "llm_call case_id=%s purpose=%s status=%s first_chunk_ms=%s total_ms=%s request_count=%s input_tokens=%s output_tokens=%s",
        case_id,
        purpose.value,
        status.value,
        first_chunk_ms,
        total_ms,
        request_count,
        input_tokens,
        output_tokens,
        extra={
            "event": "llm_call",
            "case_id": case_id,
            "purpose": purpose.value,
            "status": status.value,
            "first_chunk_ms": first_chunk_ms,
            "total_ms": total_ms,
            "request_count": request_count,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        },
    )


_log_llm_call = log_llm_call


async def _save_llm_call_and_log(
    session: AsyncSession,
    *,
    case_id: int,
    status: LlmCallStatus,
    first_chunk_ms: int | None,
    total_ms: int,
    input_tokens: int,
    output_tokens: int,
) -> int:
    """Persist an LlmCall row, commit the short session, and emit the OBS-1 log."""
    session.add(
        LlmCall(
            case_id=case_id,
            purpose=LlmPurpose.CHAT,
            status=status,
            first_chunk_ms=first_chunk_ms,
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
    _log_llm_call(
        case_id=case_id,
        purpose=LlmPurpose.CHAT,
        status=status,
        first_chunk_ms=first_chunk_ms,
        total_ms=total_ms,
        request_count=request_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    return request_count


def _normalize_utc(dt: datetime) -> datetime:
    """Ensure datetimes are timezone-aware in UTC for age comparisons."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _is_stream_stale(
    created_at: datetime | None,
    now: datetime,
    stale_after_seconds: float | None,
) -> bool:
    """Return True when a STREAMING message is eligible for recovery."""
    if stale_after_seconds is None:
        return True
    if created_at is None:
        return True
    return (now - _normalize_utc(created_at)).total_seconds() >= stale_after_seconds


def _elapsed_from(created_at: datetime | None, now: datetime) -> int:
    """Compute non-negative elapsed milliseconds from a stored timestamp."""
    if created_at is None:
        return 0
    return max(0, int((now - _normalize_utc(created_at)).total_seconds() * 1000))


async def _recover_case_rows(
    session: AsyncSession,
    case: Case,
    rows: Sequence[Message],
    *,
    now: datetime,
) -> list[tuple[int, int]]:
    """Mark orphaned STREAMING assistant rows as INTERRUPTED and record LlmCall rows."""
    recovered: list[tuple[int, int]] = []
    for row in rows:
        row.body = ""
        row.status = MessageStatus.INTERRUPTED
        case.updated_at = now
        total_ms = _elapsed_from(row.created_at, now)
        session.add(
            LlmCall(
                case_id=case.id,
                purpose=LlmPurpose.CHAT,
                status=LlmCallStatus.INTERRUPTED,
                first_chunk_ms=None,
                total_ms=total_ms,
                input_tokens=0,
                output_tokens=0,
            )
        )
        recovered.append((case.id, total_ms))
    return recovered


async def recover_stale_case_streams(
    session: AsyncSession,
    case_id: int,
    *,
    case: Case | None = None,
    stale_after_seconds: float = STALE_STREAM_TIMEOUT_SECONDS,
) -> int:
    """Recover stale STREAMING assistant messages for one case (multi-worker safe)."""
    now = datetime.now(timezone.utc)
    if case is None:
        candidates = list(
            await session.scalars(
                select(Message).where(
                    Message.case_id == case_id,
                    Message.sender_type == SenderType.ASSISTANT,
                    Message.status == MessageStatus.STREAMING,
                )
            )
        )
        if not any(_is_stream_stale(row.created_at, now, stale_after_seconds) for row in candidates):
            return 0
        case = await session.scalar(
            select(Case)
            .where(Case.id == case_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if case is None:
            return 0

    rows = list(
        await session.scalars(
            select(Message)
            .where(
                Message.case_id == case_id,
                Message.sender_type == SenderType.ASSISTANT,
                Message.status == MessageStatus.STREAMING,
            )
            .order_by(Message.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    stale_rows = [row for row in rows if _is_stream_stale(row.created_at, now, stale_after_seconds)]
    recovered = await _recover_case_rows(session, case, stale_rows, now=now)
    if not recovered:
        return 0

    await session.commit()
    request_count = (
        await session.scalar(select(func.count(LlmCall.id)).where(LlmCall.case_id == case_id))
        or 0
    )
    for _, total_ms in recovered:
        _log_llm_call(
            case_id=case_id,
            purpose=LlmPurpose.CHAT,
            status=LlmCallStatus.INTERRUPTED,
            first_chunk_ms=None,
            total_ms=total_ms,
            request_count=request_count,
            input_tokens=0,
            output_tokens=0,
        )
    return len(recovered)


async def recover_orphaned_streams(*, stale_after_seconds: float | None = None) -> int:
    """Recover leftover STREAMING assistant messages across cases (startup or sweep)."""
    now = datetime.now(timezone.utc)
    async with SessionFactory() as session:
        candidates = list(
            await session.scalars(
                select(Message)
                .where(
                    Message.sender_type == SenderType.ASSISTANT,
                    Message.status == MessageStatus.STREAMING,
                )
                .order_by(Message.case_id, Message.id)
            )
        )
        stale_case_ids = sorted(
            {
                row.case_id
                for row in candidates
                if _is_stream_stale(row.created_at, now, stale_after_seconds)
            }
        )
        if not stale_case_ids:
            return 0

        cases = {
            case.id: case
            for case in await session.scalars(
                select(Case)
                .where(Case.id.in_(stale_case_ids))
                .order_by(Case.id)
                .with_for_update(skip_locked=True)
            )
        }
        if not cases:
            return 0

        rows = list(
            await session.scalars(
                select(Message)
                .where(
                    Message.case_id.in_(list(cases)),
                    Message.sender_type == SenderType.ASSISTANT,
                    Message.status == MessageStatus.STREAMING,
                )
                .order_by(Message.case_id, Message.id)
                .with_for_update()
            )
        )
        rows_by_case: dict[int, list[Message]] = {}
        for row in rows:
            if _is_stream_stale(row.created_at, now, stale_after_seconds):
                rows_by_case.setdefault(row.case_id, []).append(row)

        recovered_entries: list[tuple[int, int]] = []
        for cid in sorted(rows_by_case):
            recovered_entries.extend(
                await _recover_case_rows(session, cases[cid], rows_by_case[cid], now=now)
            )
        if not recovered_entries:
            return 0

        await session.commit()
        counts = dict(
            (
                await session.execute(
                    select(LlmCall.case_id, func.count(LlmCall.id))
                    .where(LlmCall.case_id.in_(sorted(rows_by_case)))
                    .group_by(LlmCall.case_id)
                )
            ).all()
        )
        for cid, total_ms in recovered_entries:
            _log_llm_call(
                case_id=cid,
                purpose=LlmPurpose.CHAT,
                status=LlmCallStatus.INTERRUPTED,
                first_chunk_ms=None,
                total_ms=total_ms,
                request_count=counts.get(cid, 0),
                input_tokens=0,
                output_tokens=0,
            )
        return len(recovered_entries)


async def _finalize_aborted_stream(
    *,
    case_id: int,
    assistant_id: int | None,
    call_status: LlmCallStatus,
    first_chunk_ms: int | None,
    total_ms: int,
    input_tokens: int,
    output_tokens: int,
) -> bool:
    """Persist an interrupted/failed stream outcome in a short independent session."""
    if assistant_id is None:
        return False
    async with SessionFactory() as session:
        case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
        row = await session.get(Message, assistant_id)
        if row and row.status == MessageStatus.STREAMING:
            row.body = ""
            row.status = MessageStatus.INTERRUPTED
            if case is not None:
                case.updated_at = datetime.now(timezone.utc)
        if row:
            await _save_llm_call_and_log(
                session,
                case_id=case_id,
                status=call_status,
                first_chunk_ms=first_chunk_ms,
                total_ms=total_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            return True
        await session.commit()
        return False

# The event loop keeps only weak references to tasks, so hold them until they finish.
_cleanup_tasks: set[asyncio.Task[None]] = set()


async def _mark_interrupted(message_id: int) -> None:
    async with SessionFactory() as session:
        row = await session.get(Message, message_id, with_for_update=True)
        if row and row.status == MessageStatus.STREAMING:
            row.status = MessageStatus.INTERRUPTED
            await session.commit()


def _interrupt_in_background(message_id: int) -> None:
    """Free the chat after a disconnect.

    The request is already cancelled, so any await in it is cancelled too. A separate
    task isn't.
    """
    task = asyncio.create_task(_mark_interrupted(message_id))
    _cleanup_tasks.add(task)
    task.add_done_callback(_cleanup_tasks.discard)


async def stream_assistant(user_id: int, case_id: int, reply_to_id: int, retry: bool = False):
    cancel = asyncio.Event()
    started_perf = time.perf_counter()
    assistant_id = None
    async with SessionFactory() as session:
        case = await session.scalar(
            select(Case).join(Trip).where(
                Case.id == case_id, Trip.passenger_id == user_id
            ).with_for_update(of=Case)
        )
        if not case:
            yield sse("error", {"message": "Case not found"})
            return
        if case.status != CaseStatus.ASSISTANT:
            yield sse("done", {"status": "human_support"})
            return
        original = await session.get(Message, reply_to_id)
        if (not original or original.case_id != case_id or original.sender_id != user_id
                or original.sender_type != SenderType.PASSENGER):
            yield sse("error", {"message": "Message not found"})
            return
        newer_message = await session.scalar(select(Message.id).where(
            Message.case_id == case_id, Message.sender_type == SenderType.PASSENGER,
            Message.id > reply_to_id,
        ).limit(1))
        if newer_message is not None:
            yield sse("interrupted", {"retry_available": False, "reason": "newer_message"})
            return
        if await recover_stale_case_streams(session, case_id, case=case):
            case = await session.scalar(
                select(Case).join(Trip).where(
                    Case.id == case_id, Trip.passenger_id == user_id
                ).with_for_update(of=Case)
            )
            if not case:
                yield sse("error", {"message": "Case not found"})
                return
            if case.status != CaseStatus.ASSISTANT:
                yield sse("done", {"status": "human_support"})
                return
        existing = await session.scalar(select(Message).where(
            Message.case_id == case_id, Message.reply_to_id == reply_to_id,
            Message.sender_type == SenderType.ASSISTANT))
        if existing and existing.status == MessageStatus.COMPLETE:
            yield sse("done", {"message_id": existing.id, "body": existing.body, "duplicate": True})
            return
        if existing and existing.status == MessageStatus.INTERRUPTED and not retry:
            yield sse("interrupted", {"message_id": existing.id, "retry_available": True})
            return
        streaming = await session.scalar(select(Message).where(Message.case_id == case_id, Message.status == MessageStatus.STREAMING))
        if streaming:
            yield sse("error", {"message": "An assistant response is already running"})
            return
        prior = list(await session.scalars(select(Message).where(
            Message.case_id == case_id, Message.status == MessageStatus.COMPLETE,
            Message.sender_type.in_([SenderType.PASSENGER, SenderType.ASSISTANT])
        ).order_by(Message.id)))
        provider = get_llm_provider()
        prompt = build_assistant_prompt(prior, case_id=case_id)
        row = existing or Message(case_id=case_id, sender_type=SenderType.ASSISTANT, reply_to_id=reply_to_id,
                                  body="", status=MessageStatus.STREAMING)
        row.body = ""
        row.status = MessageStatus.STREAMING
        row.created_at = datetime.now(timezone.utc)
        session.add(row)
        try:
            await session.flush()
            assistant_id = row.id
            await session.commit()
        except asyncio.CancelledError:
            if assistant_id is not None:
                _interrupt_in_background(assistant_id)
            raise
        except Exception:
            await session.rollback()
            yield sse("error", {"message": "Assistant response could not be started"})
            return

    output = ""
    completed = False
    first_chunk_ms: int | None = None
    estimated_input_tokens = count_messages_tokens(prompt)
    input_tokens = output_tokens = 0
    llm_call_recorded = False
    last_heartbeat_perf = started_perf
    try:
        stream_iter = provider.stream_chat(prompt, cancel=cancel)
        try:
            async for part in stream_iter:
                now_perf = time.perf_counter()
                should_heartbeat = (
                    isinstance(part, TextChunk)
                    and (now_perf - last_heartbeat_perf) >= STREAM_HEARTBEAT_INTERVAL_SECONDS
                )
                async with SessionFactory() as check:
                    live = await check.get(Case, case_id)
                    streaming_row = await check.get(Message, assistant_id)
                    newer_message = await check.scalar(select(Message.id).where(
                        Message.case_id == case_id,
                        Message.sender_type == SenderType.PASSENGER,
                        Message.id > reply_to_id,
                    ).limit(1))
                    if (
                        not live
                        or live.status in (CaseStatus.IN_PROGRESS, CaseStatus.CLOSED)
                        or newer_message is not None
                        or (streaming_row is not None and streaming_row.status != MessageStatus.STREAMING)
                    ):
                        cancel.set()
                        break
                    if should_heartbeat and streaming_row is not None:
                        streaming_row.created_at = datetime.now(timezone.utc)
                        await check.commit()
                        last_heartbeat_perf = now_perf
                if isinstance(part, TextChunk):
                    if first_chunk_ms is None:
                        first_chunk_ms = _elapsed_ms(started_perf)
                    output += part.text
                    yield sse("token", {"text": part.text, "message_id": assistant_id})
                elif isinstance(part, StreamEnd):
                    completed = True
                    input_tokens, output_tokens = part.input_tokens, part.output_tokens
        finally:
            aclose = getattr(stream_iter, "aclose", None)
            if callable(aclose):
                try:
                    with anyio.CancelScope(shield=True):
                        await aclose()
                except Exception:
                    pass

        total_ms = _elapsed_ms(started_perf)
        finalized_complete = False
        async with SessionFactory() as session:
            case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
            row = await session.get(Message, assistant_id)
            newer_message = await session.scalar(select(Message.id).where(
                Message.case_id == case_id, Message.sender_type == SenderType.PASSENGER,
                Message.id > reply_to_id,
            ).limit(1))
            if row:
                can_complete = (
                    completed
                    and row.status == MessageStatus.STREAMING
                    and case is not None
                    and case.status in (CaseStatus.ASSISTANT, CaseStatus.WAITING_AGENT)
                    and newer_message is None
                )
                if can_complete:
                    row.body = output
                    row.status = MessageStatus.COMPLETE
                    case.updated_at = datetime.now(timezone.utc)
                    call_status = LlmCallStatus.COMPLETE
                    final_input_tokens, final_output_tokens = input_tokens, output_tokens
                    finalized_complete = True
                else:
                    if row.status != MessageStatus.COMPLETE:
                        row.body = ""
                        row.status = MessageStatus.INTERRUPTED
                        if case is not None:
                            case.updated_at = datetime.now(timezone.utc)
                    call_status = LlmCallStatus.INTERRUPTED
                    final_input_tokens = input_tokens if completed else estimated_input_tokens
                    final_output_tokens = output_tokens if completed else count_text_tokens(output)
                await _save_llm_call_and_log(
                    session,
                    case_id=case_id,
                    status=call_status,
                    first_chunk_ms=first_chunk_ms,
                    total_ms=total_ms,
                    input_tokens=final_input_tokens,
                    output_tokens=final_output_tokens,
                )
                llm_call_recorded = True
        if finalized_complete:
            yield sse("done", {"message_id": assistant_id})
        else:
            yield sse("interrupted", {"message_id": assistant_id})
    except (asyncio.CancelledError, GeneratorExit):
        cancel.set()
        if not llm_call_recorded and assistant_id is not None:
            total_ms = _elapsed_ms(started_perf)
            final_output_tokens = count_text_tokens(output)
            try:
                with anyio.CancelScope(shield=True):
                    llm_call_recorded = await _finalize_aborted_stream(
                        case_id=case_id,
                        assistant_id=assistant_id,
                        call_status=LlmCallStatus.INTERRUPTED,
                        first_chunk_ms=first_chunk_ms,
                        total_ms=total_ms,
                        input_tokens=estimated_input_tokens,
                        output_tokens=final_output_tokens,
                    )
            except Exception:
                logger.warning("Failed to persist interrupted LlmCall record for case_id=%s", case_id)
                _log_llm_call(
                    case_id=case_id,
                    purpose=LlmPurpose.CHAT,
                    status=LlmCallStatus.INTERRUPTED,
                    first_chunk_ms=first_chunk_ms,
                    total_ms=total_ms,
                    request_count=0,
                    input_tokens=estimated_input_tokens,
                    output_tokens=final_output_tokens,
                )
        raise
    except Exception:
        if not llm_call_recorded:
            total_ms = _elapsed_ms(started_perf)
            final_output_tokens = count_text_tokens(output)
            try:
                llm_call_recorded = await _finalize_aborted_stream(
                    case_id=case_id,
                    assistant_id=assistant_id,
                    call_status=LlmCallStatus.FAILED,
                    first_chunk_ms=first_chunk_ms,
                    total_ms=total_ms,
                    input_tokens=estimated_input_tokens,
                    output_tokens=final_output_tokens,
                )
            except Exception:
                logger.warning("Failed to persist failed LlmCall record for case_id=%s", case_id)
                _log_llm_call(
                    case_id=case_id,
                    purpose=LlmPurpose.CHAT,
                    status=LlmCallStatus.FAILED,
                    first_chunk_ms=first_chunk_ms,
                    total_ms=total_ms,
                    request_count=0,
                    input_tokens=estimated_input_tokens,
                    output_tokens=final_output_tokens,
                )
        yield sse("error", {"message": "Assistant is temporarily unavailable"})
