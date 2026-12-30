# Backend: AGENTS.md

Python 3.12, FastAPI, SQLAlchemy 2 (async), PostgreSQL. The root `AGENTS.md` applies too.

## Commands

Run from `backend/`:

```bash
uv venv --python 3.12
uv pip install -r requirements.txt
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
uv run python -m pytest
```

Use uv for everything: `uv run <command>`, never plain `pip` or `python`. To add a package, pin it in `requirements.txt` and install again.

The app and Alembic need `DATABASE_URL` in the root `.env`, with the async driver: `postgresql+asyncpg://user:password@host:5432/name`.

## Layers

Calls go `routes → services → models`. The full table is in `docs/architecture.md`.

- **Routes** handle HTTP and call one service. No queries or commits.
- **Services** hold rules, permission checks and transactions. No FastAPI imports.
- **Schemas** define what comes in and goes out. No database access.
- **Models** define tables and constraints. No business rules.

When you fill in a placeholder, replace its "not implemented" note.

## Database

- Routes take `session: SessionDep` and pass it on. Never create an engine elsewhere.
- The service that makes a change commits it, once. State, history and chat message go in the same commit.
- Lock before you check: read the row with `with_for_update()`, check the assignee and status, then change it. Lock the case first, then items in ID order.
- Back important rules with a constraint or unique index.
- Change cases through the ORM, not bulk `update()`, so `version` goes up. If only another table changed, set `case.updated_at`.
- Relationships use `lazy="raise"`. Load what you need with `joinedload` or `selectinload`.
- Import new models in `app/models/__init__.py`.
- Changing a model needs a migration: `uv run alembic revision --autogenerate -m "..."`. Read it before applying it, and never edit one that has been shared.

## API

- Someone else's data returns 404. The wrong role returns 403. A lost race or stale state returns 409.
- Every create request carries a client-generated UUID.
- Request schemas extend `RequestModel`, response schemas extend `ResponseModel`.
- Passenger and agent responses use separate schemas when they differ. Never remove private fields by hand.

## Tests

- Fixtures are in `tests/conftest.py`: `client` sends requests, `db` reads and prepares data, `seeded` adds the seed data, and `login("sara")` returns the headers of a seeded user.
- Tables are emptied before every test that uses `db`, `client`, `seeded` or `login`.
- Commit what a test prepares, because requests use their own sessions. To check a row the test already loaded, call `db.refresh(row)`.
- For two requests at once, use `asyncio.gather`. `client` returns a streamed reply only when it has ended.

## Async and the model

- Never block the event loop. Run password hashing and other slow work in a thread.
- Don't hold a database session or transaction open while waiting for the model. In streaming routes, use short `SessionFactory()` sessions instead of `SessionDep`.
