"""Agent-only endpoints for generating, reading, approving, and rejecting case summaries."""

from fastapi import APIRouter

from app.api.deps import CurrentAgent, SessionDep
from app.schemas.summary import SummaryApprove, SummaryRead
from app.services import summaries as service

router = APIRouter(tags=["summaries"])


@router.get("/cases/{case_id}/summary", response_model=SummaryRead | None)
async def get_latest_summary(
    case_id: int,
    _: CurrentAgent,
    session: SessionDep,
) -> SummaryRead | None:
    """Return the latest summary for a case, or null if none exists yet."""
    return await service.get_latest_summary(session, case_id)


@router.post("/cases/{case_id}/summaries", response_model=SummaryRead, status_code=201)
async def create_summary(
    case_id: int,
    user: CurrentAgent,
) -> SummaryRead:
    """Generate a new case summary using short DB sessions around the model call."""
    return await service.generate_summary(user, case_id)


@router.post("/cases/{case_id}/summaries/{summary_id}/approve", response_model=SummaryRead)
async def approve_summary(
    case_id: int,
    summary_id: int,
    body: SummaryApprove,
    user: CurrentAgent,
    session: SessionDep,
) -> SummaryRead:
    """Save agent edits and approve a non-outdated case summary."""
    return await service.approve_summary(session, user, case_id, summary_id, body)


@router.post("/cases/{case_id}/summaries/{summary_id}/reject", response_model=SummaryRead)
async def reject_summary(
    case_id: int,
    summary_id: int,
    user: CurrentAgent,
    session: SessionDep,
) -> SummaryRead:
    """Reject a generated or pending case summary."""
    return await service.reject_summary(session, user, case_id, summary_id)
