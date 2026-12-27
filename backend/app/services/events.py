"""Cross-session updates are read from PostgreSQL; this module exposes event formatting."""
import json


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"
