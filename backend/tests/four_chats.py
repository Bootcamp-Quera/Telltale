"""Test T11: four assistant replies stream while an agent works on another case (PERF-1, OBS-1).

With PostgreSQL running, from `backend/`:

    uv run python -m tests.four_chats

It starts the real backend with the mock model on the test database, which it deletes and
creates again. It prints the results table and fails if a check fails.
"""

import asyncio
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from httpx2 import AsyncClient
from sqlalchemy import select

from tests.conftest import create_test_database  # First: it points the app at the test database.

from app.db.session import SessionFactory, engine
from app.models import LlmCall
from app.models.enums import LlmCallStatus
from migrations.seed import PASSWORD, seed
from tests.helpers import Headers
from tests.live_server import LiveServer


@dataclass
class Chat:
    case: dict
    passenger: Headers
    text: str
    started: float = 0
    first_chunk: float = 0
    ended: float = 0
    events: str = ""
    has_first_chunk: asyncio.Event = field(default_factory=asyncio.Event)

    async def talk(self, client: AsyncClient) -> None:
        """Send a message and read the reply as it arrives."""
        self.started = time.perf_counter()
        url = f"/api/cases/{self.case['id']}"
        sent = await client.post(
            f"{url}/messages",
            headers=self.passenger,
            json={"body": self.text, "client_message_id": str(uuid4())},
        )
        sent.raise_for_status()
        async with client.stream(
            "POST",
            f"{url}/assistant/stream",
            headers=self.passenger,
            json={"reply_to_id": sent.json()["id"]},
        ) as response:
            async for text in response.aiter_text():
                self.events += text
                if not self.first_chunk and "event: token" in self.events:
                    self.first_chunk = time.perf_counter()
                    self.has_first_chunk.set()
        self.ended = time.perf_counter()


async def get(client: AsyncClient, path: str, headers: Headers) -> list | dict:
    response = await client.get(f"/api{path}", headers=headers)
    response.raise_for_status()
    return response.json()


async def log_in(client: AsyncClient, username: str) -> Headers:
    response = await client.post(
        "/api/auth/login", json={"username": username, "password": PASSWORD}
    )
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def measure(server: LiveServer) -> bool:
    async with SessionFactory() as session:
        await seed(session)
    await server.start()

    async with AsyncClient(base_url=server.url, timeout=30) as client:
        first, second, sara = [
            await log_in(client, name) for name in ("passenger1", "passenger2", "sara")
        ]
        chats = [
            Chat(case, passenger, f"مدل دقیقش را یادم نیست. شمارهٔ پیام: {uuid4().hex[:8]}")
            for passenger in (first, second)
            for case in await get(client, "/cases/mine", passenger)
            if case["status"] == "assistant"
        ]
        (other,) = await get(client, "/cases/queues/waiting", sara)

        streams = [asyncio.create_task(chat.talk(client)) for chat in chats]
        async with asyncio.timeout(10):
            await asyncio.gather(*(chat.has_first_chunk.wait() for chat in chats))

        # Every passenger is reading a reply now. Sara opens another case and saves a note.
        opened = time.perf_counter()
        await get(client, f"/cases/{other['id']}/agent", sara)
        read_done = time.perf_counter()
        note = {"body": "راننده کیف را پیدا کرده است.", "client_note_id": str(uuid4())}
        saved = await client.post(f"/api/cases/{other['id']}/notes", headers=sara, json=note)
        saved.raise_for_status()
        note_done = time.perf_counter()
        still_streaming = sum(not stream.done() for stream in streams)
        await asyncio.gather(*streams)

        notes = await get(client, f"/cases/{other['id']}/notes", sara)
        messages = [
            await get(client, f"/cases/{chat.case['id']}/messages", chat.passenger)
            for chat in chats
        ]

    async with SessionFactory() as session:
        calls = [
            (await session.scalars(select(LlmCall).where(LlmCall.case_id == chat.case["id"]))).all()
            for chat in chats
        ]

    print("| Chat | First chunk (s) | Total (s) | Model requests | Input tokens | Output tokens |")
    print("|---|---|---|---|---|---|")
    for chat, of_chat in zip(chats, calls, strict=True):
        print(
            f"| {chat.case['tracking_code']} | {chat.first_chunk - chat.started:.2f}"
            f" | {chat.ended - chat.started:.2f} | {len(of_chat)}"
            f" | {sum(call.input_tokens for call in of_chat)}"
            f" | {sum(call.output_tokens for call in of_chat)} |"
        )

    start = min(chat.started for chat in chats)
    first_end = min(chat.ended for chat in chats)
    print("\n| Agent action during the four replies | Took (ms) | Finished at (s) |")
    print("|---|---|---|")
    print(
        f"| Open {other['tracking_code']} | {(read_done - opened) * 1000:.0f}"
        f" | {read_done - start:.2f} |"
    )
    print(f"| Save a note | {(note_done - read_done) * 1000:.0f} | {note_done - start:.2f} |")
    print(f"| The first of the four replies ends | | {first_end - start:.2f} |\n")

    checks = {
        "Four chats ran": len(chats) == 4,
        "All four replies were still streaming when the note was saved": still_streaming == 4,
        # The model sends a chunk per second. Slower than that means the server is blocked.
        "Opening the case and saving the note took less than a second": note_done - opened < 1,
        "Every reply is complete": all("event: done" in chat.events for chat in chats),
        "Each chat made one model request": all(
            [call.status for call in of_chat] == [LlmCallStatus.COMPLETE] for of_chat in calls
        ),
        "The note is there once": [saved["body"] for saved in notes] == [note["body"]],
        "Each message is only in its own chat": all(
            [chat.text in [message["body"] for message in chat_messages] for chat in chats]
            == [position == own for position in range(len(chats))]
            for own, chat_messages in enumerate(messages)
        ),
        "The server logged each model request": all(
            f"llm_call case_id={chat.case['id']} " in server.log for chat in chats
        ),
    }
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    return all(checks.values())


async def main() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        server = LiveServer(Path(folder) / "server.log")
        try:
            return await measure(server)
        finally:
            server.kill()
            await engine.dispose()


if __name__ == "__main__":
    create_test_database()
    raise SystemExit(0 if asyncio.run(main()) else 1)
