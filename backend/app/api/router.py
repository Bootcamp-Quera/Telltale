from fastapi import APIRouter

from app.api.routes import auth, cases, items, messages, reservations, summaries, trips, updates

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(cases.router)
api_router.include_router(messages.router)
api_router.include_router(summaries.router)
api_router.include_router(trips.router)
api_router.include_router(updates.router)
api_router.include_router(items.router)
api_router.include_router(reservations.router)
