"""The backend as a real process, for checks that need real streaming or a real crash."""

import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path

from httpx2 import AsyncClient, TransportError

from app.db.session import engine

BACKEND = Path(__file__).resolve().parents[1]


class LiveServer:
    """Uses the test database, on a free port. The model is the mock unless `settings` says other."""

    def __init__(self, log_file: Path, settings: dict[str, str] | None = None) -> None:
        if not (engine.url.database or "").endswith("_test"):
            raise RuntimeError("Import tests.conftest before the app, or this uses your own data")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self._port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{self._port}"
        self._log_file = log_file
        self._settings = settings or {}
        self._process: subprocess.Popen | None = None

    @property
    def log(self) -> str:
        return self._log_file.read_text(encoding="utf-8")

    async def start(self) -> None:
        environment = {
            **os.environ,
            "DATABASE_URL": engine.url.render_as_string(hide_password=False),
            "LLM_MODE": "mock",
            "LLM_MOCK_FAIL_AFTER_CHUNKS": "",
            "PYTHONUTF8": "1",
            **self._settings,
        }
        command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self._port)]
        with self._log_file.open("a", encoding="utf-8") as log:
            self._process = subprocess.Popen(
                command, cwd=BACKEND, env=environment, stdout=log, stderr=subprocess.STDOUT
            )
        async with AsyncClient(base_url=self.url) as client, asyncio.timeout(40):
            while True:
                if self._process.poll() is not None:
                    raise RuntimeError(f"The server didn't start:\n{self.log}")
                try:
                    await client.get("/openapi.json")
                    return
                except TransportError:
                    await asyncio.sleep(0.1)

    def kill(self) -> None:
        """End the process at once, like a crash: no shutdown code runs."""
        if self._process is not None:
            self._process.kill()
            self._process.wait()
            self._process = None
