"""Try the real model once: one reply in a chat and one summary (LLM-1).

Put LLM_API_KEY, and if needed LLM_BASE_URL and LLM_MODEL, in the root `.env`. Leave
LLM_MODE=mock there: only this command uses the real model. From `backend/`:

    uv run python -m tests.real_model

It makes two real requests, which can cost money. It uses the test database, which it
deletes and creates again, and sends only made-up text.
"""

import asyncio
import tempfile
from pathlib import Path

from httpx2 import AsyncClient

from app.core.config import Settings

# Read before the next import, which replaces them with the mock's settings.
SETTINGS = Settings()

from tests.conftest import create_test_database  # noqa: E402, I001  Points the app at the test database.

from app.db.session import SessionFactory, engine  # noqa: E402
from migrations.seed import seed  # noqa: E402
from tests.four_chats import Chat, get, log_in  # noqa: E402
from tests.live_server import LiveServer  # noqa: E402


async def try_model(server: LiveServer) -> bool:
    async with SessionFactory() as session:
        await seed(session)
    await server.start()
    async with AsyncClient(base_url=server.url, timeout=120) as client:
        passenger, sara = await log_in(client, "passenger1"), await log_in(client, "sara")
        case = next(
            case
            for case in await get(client, "/cases/mine", passenger)
            if case["status"] == "assistant"
        )
        chat = Chat(case, passenger, "رنگش قهوه‌ای بود، ولی مدلش را یادم نیست.")
        await chat.talk(client)
        messages = await get(client, f"/cases/{case['id']}/messages", passenger)
        summarised = await client.post(f"/api/cases/{case['id']}/summaries", headers=sara)

    print("\nChat")
    for message in messages:
        print(f"  {message['sender_type']} ({message['status']}): {message['body']}")
    if chat.first_chunk:
        print(f"\nFirst chunk: {chat.first_chunk - chat.started:.2f} s")
    print(f"Total: {chat.ended - chat.started:.2f} s")
    print(f"Chunks: {chat.events.count('event: token')}")
    print(f"\nSummary ({summarised.status_code})\n{summarised.text}\n")
    print("Server log")
    for line in server.log.splitlines():
        if "llm_call" in line or "Model request failed" in line:
            print(f"  {line}")

    checks = {
        "The reply is complete": "event: done" in chat.events
        and messages[-1]["status"] == "complete",
        "The summary is ready": summarised.status_code == 201
        and summarised.json()["status"] == "ready",
    }
    print()
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    return all(checks.values())


async def main() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        server = LiveServer(
            Path(folder) / "server.log",
            {
                "LLM_MODE": "remote",
                "LLM_API_KEY": SETTINGS.llm_api_key.get_secret_value(),
                "LLM_BASE_URL": SETTINGS.llm_base_url,
                "LLM_MODEL": SETTINGS.llm_model,
            },
        )
        try:
            return await try_model(server)
        finally:
            server.kill()
            await engine.dispose()


if __name__ == "__main__":
    if not SETTINGS.llm_api_key.get_secret_value().strip():
        raise SystemExit("LLM_API_KEY is empty. Add it to the root .env file.")
    print(f"Model: {SETTINGS.llm_model} at {SETTINGS.llm_base_url}")
    create_test_database()
    raise SystemExit(0 if asyncio.run(main()) else 1)
