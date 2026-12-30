"""Assistant streaming. Only complete output is committed as a complete response."""
import asyncio
from datetime import datetime, timezone
from sqlalchemy import select
from app.db.session import SessionFactory
from app.models import Case, Message, Trip, LlmCall
from app.models.enums import CaseStatus, LlmCallStatus, LlmPurpose, MessageStatus, SenderType
from app.services.llm import get_llm_provider, ChatMessage, TextChunk, StreamEnd
from app.services.events import sse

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
    started = datetime.now(timezone.utc)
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
        prompt = [ChatMessage("system", "You are Telltale's lost-and-found assistant. Ask only for missing details. Be concise and kind.")]
        prompt.extend(ChatMessage("user" if m.sender_type == SenderType.PASSENGER else "assistant", m.body) for m in prior)
        row = existing or Message(case_id=case_id, sender_type=SenderType.ASSISTANT, reply_to_id=reply_to_id,
                                  body="", status=MessageStatus.STREAMING)
        row.body = ""
        row.status = MessageStatus.STREAMING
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
    input_tokens = output_tokens = 0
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
                output += part.text
                yield sse("token", {"text": part.text, "message_id": assistant_id})
            elif isinstance(part, StreamEnd):
                completed = True
                input_tokens, output_tokens = part.input_tokens, part.output_tokens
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
                    session.add(LlmCall(case_id=case_id, purpose=LlmPurpose.CHAT, status=LlmCallStatus.COMPLETE,
                                        first_chunk_ms=None, total_ms=int((datetime.now(timezone.utc)-started).total_seconds()*1000),
                                        input_tokens=input_tokens, output_tokens=output_tokens))
                else:
                    row.status = MessageStatus.INTERRUPTED
                    session.add(LlmCall(case_id=case_id, purpose=LlmPurpose.CHAT, status=LlmCallStatus.INTERRUPTED,
                                        first_chunk_ms=None, total_ms=int((datetime.now(timezone.utc)-started).total_seconds()*1000),
                                        input_tokens=input_tokens, output_tokens=output_tokens))
                await session.commit()
        if completed:
            yield sse("done", {"message_id": assistant_id})
        else:
            yield sse("interrupted", {"message_id": assistant_id})
    except (asyncio.CancelledError, GeneratorExit):
        cancel.set()
        _interrupt_in_background(assistant_id)
        raise
    except Exception:
        async with SessionFactory() as session:
            row = await session.get(Message, assistant_id) if assistant_id else None
            if row:
                row.status = MessageStatus.INTERRUPTED
                await session.commit()
        yield sse("error", {"message": "Assistant is temporarily unavailable"})
