"""Assistant streaming. Only complete output is committed as a complete response."""
import asyncio
import logging
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import SessionFactory
from app.models import Case, Message, Trip, LlmCall
from app.models.enums import CaseStatus, LlmCallStatus, LlmPurpose, MessageStatus, SenderType
from app.services.llm import (
    ChatMessage,
    StreamEnd,
    TextChunk,
    count_messages_tokens,
    count_text_tokens,
    get_llm_provider,
)
from app.services.events import sse

logger = logging.getLogger(__name__)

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


def _elapsed_ms(started_perf: float) -> int:
    """Return non-negative elapsed milliseconds since started_perf."""
    return max(0, int((time.perf_counter() - started_perf) * 1000))


def _log_llm_call(
    *,
    case_id: int,
    purpose: LlmPurpose,
    status: LlmCallStatus,
    first_chunk_ms: int | None,
    total_ms: int,
    request_count: int,
    input_tokens: int,
    output_tokens: int,
) -> None:
    """Emit structured observability log for an LLM call without secrets or message text."""
    level = logging.ERROR if status == LlmCallStatus.FAILED else logging.INFO
    logger.log(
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
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
            assistant_id = row.id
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
    try:
        async for part in provider.stream_chat(prompt, cancel=cancel):
            async with SessionFactory() as check:
                live = await check.get(Case, case_id)
                newer_message = await check.scalar(select(Message.id).where(
                    Message.case_id == case_id,
                    Message.sender_type == SenderType.PASSENGER,
                    Message.id > reply_to_id,
                ).limit(1))
                if (not live or live.status in (CaseStatus.IN_PROGRESS, CaseStatus.CLOSED)
                        or newer_message is not None):
                    cancel.set()
                    break
            if isinstance(part, TextChunk):
                if first_chunk_ms is None:
                    first_chunk_ms = _elapsed_ms(started_perf)
                output += part.text
                yield sse("token", {"text": part.text, "message_id": assistant_id})
            elif isinstance(part, StreamEnd):
                completed = True
                input_tokens, output_tokens = part.input_tokens, part.output_tokens
        total_ms = _elapsed_ms(started_perf)
        async with SessionFactory() as session:
            row = await session.get(Message, assistant_id)
            case = await session.get(Case, case_id)
            newer_message = await session.scalar(select(Message.id).where(
                Message.case_id == case_id, Message.sender_type == SenderType.PASSENGER,
                Message.id > reply_to_id,
            ).limit(1))
            if row:
                if completed and case and case.status in (CaseStatus.ASSISTANT, CaseStatus.WAITING_AGENT) and newer_message is None:
                    row.body = output
                    row.status = MessageStatus.COMPLETE
                    case.updated_at = datetime.now(timezone.utc)
                    call_status = LlmCallStatus.COMPLETE
                    final_input_tokens, final_output_tokens = input_tokens, output_tokens
                else:
                    row.status = MessageStatus.INTERRUPTED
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
        if completed:
            yield sse("done", {"message_id": assistant_id})
        else:
            yield sse("interrupted", {"message_id": assistant_id})
    except asyncio.CancelledError:
        cancel.set()
        if not llm_call_recorded and assistant_id is not None:
            total_ms = _elapsed_ms(started_perf)
            final_output_tokens = count_text_tokens(output)
            async with SessionFactory() as session:
                row = await session.get(Message, assistant_id)
                if row and row.status == MessageStatus.STREAMING:
                    row.status = MessageStatus.INTERRUPTED
                if row:
                    await _save_llm_call_and_log(
                        session,
                        case_id=case_id,
                        status=LlmCallStatus.INTERRUPTED,
                        first_chunk_ms=first_chunk_ms,
                        total_ms=total_ms,
                        input_tokens=estimated_input_tokens,
                        output_tokens=final_output_tokens,
                    )
                    llm_call_recorded = True
                else:
                    await session.commit()
        raise
    except Exception:
        if not llm_call_recorded:
            total_ms = _elapsed_ms(started_perf)
            final_output_tokens = count_text_tokens(output)
            try:
                async with SessionFactory() as session:
                    row = await session.get(Message, assistant_id) if assistant_id else None
                    if row and row.status == MessageStatus.STREAMING:
                        row.status = MessageStatus.INTERRUPTED
                    if row:
                        await _save_llm_call_and_log(
                            session,
                            case_id=case_id,
                            status=LlmCallStatus.FAILED,
                            first_chunk_ms=first_chunk_ms,
                            total_ms=total_ms,
                            input_tokens=estimated_input_tokens,
                            output_tokens=final_output_tokens,
                        )
                        llm_call_recorded = True
                    else:
                        await session.commit()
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
