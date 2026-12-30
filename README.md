# Telltale

**An AI-powered Lost & Found Management Platform**

Telltale helps passengers recover belongings forgotten during their rides through AI-assisted reporting, intelligent item matching, and coordinated support operations.

## Core Features

- Passenger authentication and trip management
- AI-powered conversational reporting
- Real-time chat and support management
- Lost item registration and matching
- Item reservation and delivery tracking
- Support agent dashboard

## Tech Stack

### Frontend
- React
- TypeScript
- Tailwind CSS

### Backend
- Python
- FastAPI
- Pydantic
- SQLAlchemy

### Database
- PostgreSQL
- Alembic

## Repository Structure

- `frontend/` — Web application
- `backend/` — Backend API
- `docs/` — Technical documentation

## Getting Started

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), a running PostgreSQL, and [Node.js](https://nodejs.org/) with [pnpm](https://pnpm.io/installation) for the frontend.

### 1. Create the database

Start the local PostgreSQL container from the project root:

```bash
docker compose up -d
```

Check that the `db` service is running and shows `(healthy)` in its status:

```bash
docker compose ps
```

This matches the default `DATABASE_URL` in `.env.example`:

```text
DATABASE_URL=postgresql+asyncpg://telltale:telltale@localhost:5432/telltale
```

To stop the database while keeping your data:

```bash
docker compose down
```

To stop the database and delete its data volume:

```bash
docker compose down -v
```

Alternatively, if you already have PostgreSQL installed locally, create an empty database named `telltale` and use your own credentials in `.env`:

```bash
createdb telltale
```

### 2. Add your settings

From the project root:

```bash
cp .env.example .env
```

In `.env`, set `DATABASE_URL` and `SECRET_KEY` (at least 16 characters). Mock AI mode (`LLM_MODE=mock`) works without an `LLM_API_KEY`. Never commit `.env`.

### 3. Create the virtual environment

From the project root:

```bash
cd backend
uv venv --python 3.12
```

uv downloads Python 3.12 if you don't have it. You don't need to activate the environment, because `uv run` uses it automatically.

### 4. Install the requirements

```bash
uv pip install -r requirements.txt
```

### 5. Create the tables

From `backend/`:

```bash
uv run alembic upgrade head
```

### 6. Add test data

```bash
uv run python -m migrations.seed
```

Running it again adds nothing. Every account's password is `telltale-demo`:

| Username | Role |
|---|---|
| `passenger1` | Passenger, left the shared car at 19:24 |
| `passenger2` | Passenger, left the shared car at 19:51 |
| `sara` | Support agent |
| `amir` | Support agent |

It also adds four chats with the assistant and one case waiting for an agent.

To delete all data and start again:

```bash
uv run alembic downgrade base
uv run alembic upgrade head
uv run python -m migrations.seed
```

### 7. Start the backend

```bash
uv run uvicorn app.main:app --reload
```

Open the API docs at http://localhost:8000/docs.

### 8. Start the frontend

In a second terminal, from the project root:

```bash
cd frontend
pnpm install
pnpm dev
```

Open http://localhost:5173. Leave `VITE_API_BASE_URL` empty: the dev server forwards `/api` to port 8000. Tabs of one browser share a login, so use a private window to be a passenger and an agent at the same time.

### Changing a model

After editing a file in `backend/app/models/`, create a migration:

```bash
uv run alembic revision --autogenerate -m "describe the change"
```

Read the generated file, then apply it:

```bash
uv run alembic upgrade head
```

### Running the tests

With PostgreSQL running, from `backend/`:

```bash
uv run python -m pytest
```

No internet, API key or seed data is needed. The tests use their own database, named like yours with `_test` added (`telltale_test`). Every run deletes it and creates it again, so your data is never touched and there is nothing to reset. To use another server, set the `TEST_DATABASE_URL` environment variable; the database name must end in `_test`.
