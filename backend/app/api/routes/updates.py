"""SSE updates backed by PostgreSQL polling (multi-worker safe, no broker required)."""
import asyncio
from datetime import datetime, timezone
from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from app.api.deps import CurrentUser
from app.db.session import SessionFactory
from app.models import Case, Trip
from app.models.enums import UserRole
from app.services.events import sse

router = APIRouter(tags=["updates"])

@router.get("/events")
async def events(user: CurrentUser, since: datetime | None = Query(default=None)):
    async def generate():
        cursor = since or datetime.now(timezone.utc)
        seen_versions: dict[int, int] = {}
        last_heartbeat = asyncio.get_running_loop().time()
        while True:
            emitted = False
            async with SessionFactory() as session:
                query = select(Case.id, Case.status, Case.assignee_id, Case.updated_at, Case.version).where(Case.updated_at >= cursor)
                if user.role == UserRole.PASSENGER:
                    query = query.join(Trip).where(Trip.passenger_id == user.id)
                rows = (await session.execute(query.order_by(Case.updated_at))).all()
            for row in rows:
                cursor = max(cursor, row.updated_at)
                if seen_versions.get(row.id, 0) >= row.version:
                    continue
                seen_versions[row.id] = row.version
                emitted = True
                payload = {"case_id": row.id, "status": row.status.value,
                           "updated_at": row.updated_at, "version": row.version}
                if user.role == UserRole.AGENT:
                    payload["assignee_id"] = row.assignee_id
                yield sse("case_update", payload)
            now = asyncio.get_running_loop().time()
            if not emitted and now - last_heartbeat >= 10:
                yield ": keepalive\\n\\n"
                last_heartbeat = now
            await asyncio.sleep(1)
    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
