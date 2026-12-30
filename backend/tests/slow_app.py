"""The real app, but agents get their case list and case detail 3 seconds late.

Only for test T12, a late response after a transfer. From `backend/`, run this in place
of the normal server:

    uvicorn tests.slow_app:app
"""

import asyncio
import re

from starlette.types import Message, Receive, Scope, Send

from app.main import app as real_app

DELAY_SECONDS = 3
AGENT_CASE_READ = re.compile(r"/api/cases/(queues/\w+|\d+/agent)")


async def app(scope: Scope, receive: Receive, send: Send) -> None:
    is_slow = (
        scope["type"] == "http"
        and scope["method"] == "GET"
        and AGENT_CASE_READ.fullmatch(scope["path"]) is not None
    )

    async def send_late(message: Message) -> None:
        # The database was already read, so the answer gets old while it waits here.
        if message["type"] == "http.response.start":
            await asyncio.sleep(DELAY_SECONDS)
        await send(message)

    await real_app(scope, receive, send_late if is_slow else send)
