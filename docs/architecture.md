# Telltale: architecture

Where each piece of code goes, and the design behind the data model. Requirements are in [requirements.md](requirements.md).

## Status

| Part | State |
|---|---|
| Database models, engine and session, Pydantic schemas | Implemented |
| Session per request (`SessionDep`), clean shutdown, Alembic with a first migration | Implemented |
| `main.py`, `api/router.py`, `core/config.py` | Minimal, no endpoints |
| Services, routes, user and role checks in `api/deps.py`, security, errors, frontend | Placeholders |
| Tests, seed data | Not started |

## Layers

```mermaid
flowchart LR
  C["Client"] --> R["api/routes"] --> S["services"] --> M["models"] --> D[("PostgreSQL")]
  R -.- P["schemas"]
  S -.- L["services/llm.py"]
```

Each layer calls only the one to its right.

| Layer | Responsible for | Must not |
|---|---|---|
| `api/routes/` | URL, HTTP method, request and response schema, one service call | Query, commit, or decide business rules |
| `api/deps.py` | Session, current user and role for a request | Check access to a specific case |
| `schemas/` | Validating input, choosing which fields leave the server | Touch the database |
| `services/` | Business rules, access to a specific record, transactions | Import FastAPI |
| `models/` | Tables, relationships, constraints | Hold business rules |
| `db/` | Engine, sessions, model base class | Know about features |
| `migrations/` | Every change to the database schema | Be edited after it is shared |
| `core/` | Settings, password and JWT helpers, error types | Know about features |

## Where does my code go?

| Task | Place |
|---|---|
| Add a URL | `api/routes/<feature>.py`, then include it in `api/router.py` |
| Reject an empty message | `schemas/message.py` |
| Hide a field from passengers | A separate response schema in `schemas/` |
| Require the agent role | `api/deps.py` |
| Allow only the assigned agent to reply | `services/messages.py` |
| Save a delivery, its history and chat message together | `services/reservations.py`, in one commit |
| Prevent two active reservations | Unique index in `models/item.py`, handled in `services/reservations.py` |
| Add a column | `models/` and a new migration, plus the schema if clients need it |
| Read a new environment variable | `core/config.py` and `.env.example` |
| Call the AI model | `services/llm.py` only |

**Example: "Record delivery".** `routes/reservations.py` receives the request. `deps.py` confirms the user is an agent. `services/reservations.py` locks the case, checks the assignee, updates the reservation and case, adds history and the chat message, and commits once. The route returns `ReservationRead`.

## Folders

```text
Telltale/
├── AGENTS.md
├── docs/
├── backend/
│   ├── AGENTS.md
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── migrations/
│   └── app/
│       ├── main.py
│       ├── core/       config, security, errors
│       ├── db/         base, session
│       ├── models/     user, trip, case, item, event, llm, enums
│       ├── schemas/    user, trip, case, message, item, reservation, event, summary
│       ├── services/   auth, trips, cases, messages, items, reservations, assistant, llm
│       └── api/
│           ├── deps.py
│           ├── router.py
│           └── routes/ auth, trips, cases, messages, items, reservations, summaries
└── frontend/
    ├── AGENTS.md
    └── src/
        ├── app/        routes and login guard
        ├── features/   one folder per feature
        ├── components/ UI shared by several features
        └── lib/        API client, SSE reader
```

There is no repository layer, because the SQLAlchemy session already does that job at this size.

## Database connection

- `db/session.py` creates one engine for the app. `get_session()` gives each request its own session and always closes it.
- Routes declare `session: SessionDep` and pass it to a service.
- The service commits. If it doesn't, or if it fails, everything rolls back. A delivery, its history and its chat message therefore save together or not at all (CON-3).
- `main.py` closes the engine's connections on shutdown.
- Alembic creates and changes the tables. The app never does.

## Data model

```mermaid
erDiagram
  users ||--o{ trips : takes
  vehicles ||--o{ trips : used_for
  trips ||--o{ cases : has
  users |o--o{ cases : assigned_to
  cases ||--o{ messages : contains
  cases ||--o{ internal_notes : has
  cases ||--o{ case_summaries : has
  cases ||--o{ llm_calls : logs
  vehicles ||--o{ driver_reports : found_in
  items ||--|{ driver_reports : described_by
  items |o--o{ items : merged_into
  items ||--o{ reservations : claimed_by
  cases ||--o{ reservations : claims
  cases |o--o{ history_events : records
  items |o--o{ history_events : records
```

- **An item is not a driver report.** `items` is the physical object, and `driver_reports` is what a driver said on one call, with its own code. Reservations point at the item, so two codes for one item share one reservation (DUP-1).
- **The database prevents double reservations.** A partial unique index allows one `active` or `delivered` reservation per item (RES-1, RES-3).
- **Item status is not stored.** It comes from the reservations, so the two can't disagree.
- **Private data is separate.** Notes have their own table. `private_mark` appears only in agent schemas.
- **Each case has a `version`** that goes up on every ORM update. The frontend ignores a response older than what it shows (CON-1).
- **Client IDs are unique**, so a repeated create, message, note or reservation can't be saved twice (MSG-1).
