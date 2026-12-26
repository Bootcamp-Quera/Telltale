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

Only the backend runs so far, and it has no endpoints yet. The frontend is a folder structure.

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and a running PostgreSQL.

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

In `.env`, set `DATABASE_URL` with your own username and password. The app doesn't start without it:

```text
DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@localhost:5432/telltale
```

The other settings aren't used yet. Never commit `.env`.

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

### 6. Start the app

```bash
uv run uvicorn app.main:app --reload
```

Open the API docs at http://localhost:8000/docs.

### Changing a model

After editing a file in `backend/app/models/`, create a migration:

```bash
uv run alembic revision --autogenerate -m "describe the change"
```

Read the generated file, then apply it:

```bash
uv run alembic upgrade head
```
