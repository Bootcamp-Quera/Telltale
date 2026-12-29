"""Endpoints for login and the current user."""

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep
from app.models import User
from app.schemas.user import LoginRequest, TokenResponse, UserRead
from app.services import auth as auth_service
from app.api.deps import CurrentAgent
from app.schemas.user import UserSummary
from app.services.cases import list_agents

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(body: LoginRequest, session: SessionDep) -> TokenResponse:
    token = await auth_service.login(session, body.username, body.password)
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserRead)
async def read_me(user: CurrentUser) -> User:
    return user


@router.get("/agents", response_model=list[UserSummary])
async def agents(user: CurrentAgent, session: SessionDep):
    return await list_agents(session)
