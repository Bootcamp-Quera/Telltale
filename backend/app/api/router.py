from fastapi import APIRouter

from app.api.routes import auth

api_router = APIRouter(prefix="/api")

# Add each routes module here once it has endpoints.
api_router.include_router(auth.router)
