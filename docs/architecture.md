# Telltale: architecture

Where each piece of code goes, and the design behind the data model. Requirements are in [requirements.md](requirements.md).

## Status

| Part                                                                                | State                                                                                |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| Database models, engine and session, Pydantic schemas                               | Implemented                                                                          |
| Session per request (`SessionDep`), clean shutdown, Alembic with a first migration  | Implemented                                                                          |
| Error types (`core/errors.py`) and API exception handlers (`main.py`)               | Implemented                                                                          |
| CORS middleware in `main.py`, origins from `CORS_ORIGINS`                           | Implemented                                                                          |
| `services/llm.py`                                                                   | Provider contract, deterministic offline mock, and OpenAI-compatible remote provider |
| Password hashing and JWT (`core/security.py`), user and role checks (`api/deps.py`) | Implemented                                                                          |
| `POST /api/auth/login`, `GET /api/auth/me`                                          | Implemented                                                                          |
| Case, message, assistant, trip and live-update services/routes                      | Implemented for Task 2                                                               |
| `GET /api/trips` (passenger), `GET /api/vehicles` (agent)                           | Implemented                                                                          |
| Seed data (`migrations/seed.py`)                                                    | Implemented                                                                          |
| Login, session handling and trips page frontend                                     | Implemented                                                                          |
| Passenger chat and support panel frontend                                           | Implemented for Task 2                                                               |
| Agent found items and reservations                                                  | Backend and item workspace implemented on `feat/found-items`; feature tests remain   |
| Provider/SSE unit tests and development seed                                        | Implemented                                                                          |

## Layers

```mermaid
flowchart LR
  C["Client"] --> R["api/routes"] --> S["services"] --> M["models"] --> D[("PostgreSQL")]
  R -.- P["schemas"]
  S -.- L["services/llm.py"]
```

Each layer calls only the one to its right.

| Layer         | Responsible for                                                 | Must not                                |
| ------------- | --------------------------------------------------------------- | --------------------------------------- |
| `api/routes/` | URL, HTTP method, request and response schema, one service call | Query, commit, or decide business rules |
| `api/deps.py` | Session, current user and role for a request                    | Check access to a specific case         |
| `schemas/`    | Validating input, choosing which fields leave the server        | Touch the database                      |
| `services/`   | Business rules, access to a specific record, transactions       | Import FastAPI                          |
| `models/`     | Tables, relationships, constraints                              | Hold business rules                     |
| `db/`         | Engine, sessions, model base class                              | Know about features                     |
| `migrations/` | Every change to the database schema                             | Be edited after it is shared            |
| `core/`       | Settings, password and JWT helpers, error types                 | Know about features                     |

## Where does my code go?

| Task                                                   | Place                                                                          |
| ------------------------------------------------------ | ------------------------------------------------------------------------------ |
| Add a URL                                              | `api/routes/<feature>.py`, then include it in `api/router.py`                  |
| Reject an empty message                                | `schemas/message.py`                                                           |
| Hide a field from passengers                           | A separate response schema in `schemas/`, such as `AgentCaseDetail`            |
| List cars for the item form and filter                 | `trips` route and service, agents only, returning `VehicleRead`                |
| List agents for a transfer                             | `auth` route and service, agents only, returning `UserSummary`                 |
| Explain why a report matches an item                   | `services/items.py`, as `MatchReason` codes that the frontend shows in Persian |
| Search found items and derive status                   | `GET /api/items` in `routes/items.py`; supports tracking code, vehicle, type and status filters |
| Reserve or cancel a found item                         | `POST /api/reservations` and `POST /api/reservations/{id}/cancel`; the service locks the case before the item and writes history and passenger outcome in the same commit |
| Deliver or close a case                                | Reservation delivery and case closure services write state, history, and any passenger outcome in one commit |
| Agent found-item workflow UI                           | `features/items/Items.tsx`; the app shell switches between the support panel and item workspace |
| Require the agent role                                 | `api/deps.py`                                                                  |
| Allow only the assigned agent to reply                 | `services/messages.py`                                                         |
| Save a delivery, its history and chat message together | `services/reservations.py`, in one commit                                      |
| Prevent two active reservations                        | Unique index in `models/item.py`, handled in `services/reservations.py`        |
| Add a column                                           | `models/` and a new migration, plus the schema if clients need it              |
| Read a new environment variable                        | `core/config.py` and `.env.example`                                            |
| Call the AI model                                      | `services/llm.py` only                                                         |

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

## Login and roles

- `POST /api/auth/login` returns a JWT that holds only the user ID and expiry. The role is read from the database on every request (AUTH-2).
- Routes declare `CurrentUser`, `CurrentPassenger` or `CurrentAgent` from `api/deps.py`. No token gives `401`, the wrong role `403`.
- These dependencies check the role only. Access to a specific record is checked in its service (AUTH-3).
- They load the user in their own short session, so a streaming route holds no connection while it waits for the model. The `User` they return is detached: use its columns, and don't modify it.
- Logging out means the client deletes the token. The server keeps no session list, so a token works until it expires.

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
- **Client IDs are unique**, so a repeated case, message, note, driver report or reservation can't be saved twice (MSG-1, ITEM-1).

## Errors

Services raise `AppError` subclasses from `core/errors.py` and `main.py` converts all API errors to one JSON shape:

```json
{ "code": "not_found", "message": "Case not found" }
```

Validation errors (`422`) add `"details": [{"field": "<dotted path>", "message": "<reason>"}]`.

| Code                  | HTTP status | Raised for                                                           |
| --------------------- | ----------- | -------------------------------------------------------------------- |
| `unauthorized`        | `401`       | Missing or invalid credentials (`UnauthorizedError`)                 |
| `invalid_credentials` | `401`       | Wrong username or password at login                                  |
| `token_expired`       | `401`       | The session ended; the client asks the user to log in again (AUTH-4) |
| `forbidden`           | `403`       | Role or ownership check failed (`ForbiddenError`)                    |
| `not_found`           | `404`       | Missing resource or another user's case (`NotFoundError`)            |
| `method_not_allowed`  | `405`       | Unsupported HTTP method on a route                                   |
| `conflict`            | `409`       | Lost race, stale state, or duplicate conflict (`ConflictError`)      |
| `validation_error`    | `422`       | Invalid request payload or domain validation (`ValidationError`)     |
| `http_error`          | other       | Fallback for other HTTP exceptions                                   |

## Task 2 implementation notes

- Passenger case creation validates trip ownership and saves the initial description as the first passenger message.
- Passenger message IDs and case request IDs are protected by database unique constraints already present in the schema. Assistant replies use a new partial unique index on `messages.reply_to_id`.
- Assistant output is stored as `streaming` while generated and becomes `complete` only after a provider completion event. Disconnects and handover mark it `interrupted`.
- Case claim and transfer lock the case row. Replies lock and re-check the current assignee before commit.
- Internal notes remain in `internal_notes`; passenger message APIs never query or serialize them.
- `/api/events` polls PostgreSQL once per second and scopes updates to the authenticated user. This avoids adding a broker and works across backend workers.
- The frontend uses a single typed API client, Persian RTL layouts, per-user/per-case local drafts, and `react-markdown` without raw HTML support.

## Frontend session, pages and drafts

- `features/auth/useSession.ts` owns the login state. Only a `401` for the current token ends the session. When the server can't be reached, the token is kept and the user can retry.
- `lib/api.ts` turns error codes into Persian text. The backend's `message` is for developers and is not shown.
- Passenger pages live in the URL hash (`app/route.ts`): `#/trips`, `#/reports`, `#/reports/<case ID>` and `#/reports/new/<trip ID>`. After an expired session, the same user returns to the same page; a different user starts at the trips page.
- Drafts are in `localStorage`, keyed by user and case, or by user alone for a report that is not submitted yet. Logging out keeps them for that account.
