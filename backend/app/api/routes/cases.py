"""Passenger case endpoints and agent case actions."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import CurrentAgent, CurrentPassenger, SessionDep
from app.models.enums import ItemType
from app.schemas.case import AgentCaseDetail, CaseClose, CaseCreate, CaseDetail, CaseRead, CaseTransfer
from app.schemas.message import CaseEventRead
from app.services import cases as service

router = APIRouter(prefix="/cases", tags=["cases"])


@router.post("", response_model=CaseDetail, status_code=201)
async def create_case(
    body: CaseCreate,
    user: CurrentPassenger,
    session: SessionDep,
) -> CaseDetail:
    return await service.create_case(session, user, body)


@router.get("/mine", response_model=list[CaseRead])
async def mine(user: CurrentPassenger, session: SessionDep) -> list[CaseRead]:
    return await service.list_passenger_cases(session, user)


@router.get("/queues/{queue}", response_model=list[AgentCaseDetail])
async def queues(
    queue: str,
    user: CurrentAgent,
    session: SessionDep,
    tracking_code: str | None = None,
    item_type: ItemType | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AgentCaseDetail]:
    return await service.list_agent_cases(
        session, user, queue, tracking_code, item_type, limit, offset
    )


@router.get("/{case_id}", response_model=CaseDetail)
async def passenger_detail(
    case_id: int,
    user: CurrentPassenger,
    session: SessionDep,
) -> CaseDetail:
    return await service.get_passenger_case(session, user, case_id)


@router.post("/{case_id}/request-agent", response_model=CaseRead)
async def request_agent(
    case_id: int,
    user: CurrentPassenger,
    session: SessionDep,
) -> CaseRead:
    return await service.request_agent(session, user, case_id)


@router.post("/{case_id}/claim", response_model=AgentCaseDetail)
async def claim(
    case_id: int,
    user: CurrentAgent,
    session: SessionDep,
) -> AgentCaseDetail:
    return await service.claim_case(session, user, case_id)


@router.post("/{case_id}/transfer", response_model=AgentCaseDetail)
async def transfer(
    case_id: int,
    body: CaseTransfer,
    user: CurrentAgent,
    session: SessionDep,
) -> AgentCaseDetail:
    return await service.transfer_case(session, user, case_id, body.to_agent_id)


@router.get("/{case_id}/agent", response_model=AgentCaseDetail)
async def agent_detail(
    case_id: int,
    user: CurrentAgent,
    session: SessionDep,
) -> AgentCaseDetail:
    return await service.get_agent_case(session, case_id)


@router.get("/{case_id}/history", response_model=list[CaseEventRead])
async def history(
    case_id: int,
    user: CurrentAgent,
    session: SessionDep,
) -> list[CaseEventRead]:
    await service.get_agent_case(session, case_id)
    return await service.list_history(session, case_id)


@router.post("/{case_id}/close", status_code=204)
async def close_case(
    case_id: int,
    body: CaseClose,
    session: SessionDep,
    agent: CurrentAgent,
) -> Response:
    await service.close_case(session, case_id, agent, body)
    return Response(status_code=204)
