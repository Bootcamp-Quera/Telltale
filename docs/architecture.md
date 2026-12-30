# Telltale: architecture

Where each piece of code goes, and the design behind the data model. Requirements are in [requirements.md](requirements.md).

## Status

| Part                                                                                | State                                                                                |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| Database models, engine and session, Pydantic schemas                               | Implemented                                                                          |
| Session per request (`SessionDep`), clean shutdown, Alembic with a first migration  | Implemented                                                                          |
| Error types (`core/errors.py`) and API exception handlers (`main.py`)               | Implemented                                                                          |
| CORS middleware in `main.py`, origins from `CORS_ORIGINS`                           | Implemented                                                                          |
| `services/llm.py`                                                                   | Provider contract, deterministic mock, remote provider, and AI-4 token counter       |
| Password hashing and JWT (`core/security.py`), user and role checks (`api/deps.py`) | Implemented                                                                          |
| `POST /api/auth/login`, `GET /api/auth/me`                                          | Implemented                                                                          |
| Case, message, assistant, trip and live-update services/routes                      | Implemented for Task 2                                                               |
| `GET /api/trips` (passenger), `GET /api/vehicles` (agent)                           | Implemented                                                                          |
| Seed data (`migrations/seed.py`)                                                    | Implemented                                                                          |
| Login, session handling and trips page frontend                                     | Implemented                                                                          |
| Passenger chat and support panel frontend                                           | Implemented for Task 2                                                               |
| Agent found items and reservations                                                  | Backend and item workspace implemented on `feat/found-items`; feature tests remain   |
| Pytest with a separate database; required tests T1 to T12 and both outage tests     | Implemented                                                                          |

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
| Correct a driver report | `PUT /api/items/reports/{id}`; the service locks the item, then saves the correction and a `report_updated` event in one commit. Saving without a change records nothing |
| Merge two codes for one item | `POST /api/items/{id}/merge`, agents only; `services/items.py` locks both items in ID order. See [Merging duplicate reports](#merging-duplicate-reports) |
| Show what happened to an item | `GET /api/items/{id}/history`, agents only: corrections, merges, reservations, cancellations and deliveries across all cases, with the agent, time and reason |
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
│       ├── services/   auth, trips, cases, messages, items, reservations, assistant, summaries, llm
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
- The service commits. If it doesn't, or if it fails, everything rolls back. A delivery, its history and its chat message therefore save together or not at all (CON-3). `tests/test_delivery.py` proves it: PostgreSQL drops the connection at each write and at the commit, and the state is read through a new connection.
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
  driver_reports |o--o{ history_events : corrected_in
```

- **An item is not a driver report.** `items` is the physical object, and `driver_reports` is what a driver said on one call, with its own code. Reservations point at the item, so two codes for one item share one reservation (DUP-1).
- **The database prevents double reservations.** A partial unique index allows one `active` or `delivered` reservation per item (RES-1, RES-3).
- **Item status is not stored.** It comes from the reservations, so the two can't disagree.
- **Private data is separate.** Notes have their own table. `private_mark` appears only in agent schemas.
- **Each case has a `version`** that goes up on every ORM update. The frontend ignores a response older than what it shows (CON-1).
- **Client IDs are unique**, so a repeated case, message, note, driver report or reservation can't be saved twice (MSG-1, ITEM-1).

## Merging duplicate reports

An agent confirms that two codes, such as F-71 and F-82, are one object (DUP-1). `merge_items` in `services/items.py` does this in one commit:

1. Lock both items in ID order, so opposite merges at the same time can't block each other. If another merge finished meanwhile, look up the items again.
2. If both IDs already lead to one item, return it. A repeated merge therefore records nothing.
3. Refuse if the reports name different cars (`different_vehicles`, DUP-2) or if both items are reserved or delivered (`both_items_reserved`, DUP-4).
4. Keep the item that has a reservation, or the lower ID. Move the other item's reports to it, set `merged_into_id`, and record `reports_merged` for each moved report.

Reservations and earlier history events are not moved. The history endpoint reads the events of the kept item and of everything merged into it. `merged_into_id` always points directly at the kept item, never at another merged one.

A page opened before the merge can still read the history and matches of the old ID. Reserving it is always refused with `item_merged`, even when the kept item is free, so the agent sees both reports first (DUP-3). There is no way to undo a merge.

On the items page, `features/items/MergeBox.tsx` finds the second item by code, shows both side by side, and sends the merge only after the agent confirms. When the server refuses, it shows the reason, reloads both items so the reservations behind the refusal are visible, and asks for a new confirmation. If the open item was merged by someone else, the page follows its report to the new item and keeps the typed reason. `ItemHistory.tsx` shows the history.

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
| `item_merged`         | `409`       | Reserving an item that was merged into another one (DUP-3)           |
| `both_items_reserved` | `409`       | Merging two items that are both reserved or delivered (DUP-4)        |
| `different_vehicles`  | `409`       | Merging items whose reports name different cars (DUP-2)              |
| `validation_error`    | `422`       | Invalid request payload or domain validation (`ValidationError`)     |
| `http_error`          | other       | Fallback for other HTTP exceptions                                   |

## Task 2 implementation notes

- Passenger case creation validates trip ownership and saves the initial description as the first passenger message.
- Passenger message IDs and case request IDs are protected by database unique constraints already present in the schema. Assistant replies use a new partial unique index on `messages.reply_to_id`.
- Assistant output is stored as `streaming` while generated and becomes `complete` only after a provider completion event. Disconnects and handover mark it `interrupted`.
- Case claim and transfer lock the case row. Replies lock and re-check the current assignee before commit.
- Passenger messages and internal notes also lock the case row, because each one raises `version`. Simultaneous writers take turns instead of failing, and a message that waited behind a close is rejected with `409`.
- Internal notes remain in `internal_notes`; passenger message APIs never query or serialize them.
- `/api/events` polls PostgreSQL once per second and scopes updates to the authenticated user. This avoids adding a broker and works across backend workers.
- The frontend uses a single typed API client, Persian RTL layouts, per-user/per-case local drafts, and `react-markdown` without raw HTML support.

## Task 4.2 observability and token counting notes

- `services/llm.py` implements the `AI-4` token counting helpers (`count_text_tokens`, `count_message_tokens`, `count_messages_tokens`) used by `MockProvider`, `RemoteProvider` fallback estimation, and streaming failure/interruption accounting.
- `services/assistant.py` records `first_chunk_ms`, `total_ms`, `input_tokens`, `output_tokens`, and `LlmCallStatus` (`complete`, `interrupted`, `failed`) in `llm_calls` via short `SessionFactory()` sessions after streaming ends, and emits structured `app.services.assistant` logs per chat call including per-case `request_count` without secrets or message text (`OBS-1`). `show_app_logs` in `main.py` prints them, because Uvicorn sets up only its own logs.

## Task 4.3 assistant prompt notes

- `services/assistant.py` defines `ASSISTANT_SYSTEM_PROMPT` and `build_assistant_prompt(messages, case_id=...)` to enforce the `AI-1` missing-details-only behavior in concise Persian and the `AI-7` / `AGENTS.md` Rule 4 chat-text-only boundary: only `MessageStatus.COMPLETE` `PASSENGER` and `ASSISTANT` messages from that single case are included, ordered chronologically, while non-chat senders, incomplete messages, notes, driver reports, private marks, and cross-case data are excluded.
- `services/llm.py` enhances `MockProvider.stream_chat` via `_build_mock_chunks` so offline mock replies inspect only passenger (`user`) turns and omit detail categories already stated (color, brand/model, distinctive marks/contents, vehicle location, size/material) while preserving `LLM-2` 4-chunk timing, failure injection, and cancellation semantics.

## Real model connection

- `RemoteProvider` in `services/llm.py` works with any OpenAI-compatible API (LLM-1). The project uses AvalAI. Only `finish_reason=stop` counts as a complete reply. A cut-off, empty or broken reply fails, so it is never stored as complete (HAND-4).
- Requests are never repeated by the library, and 30 seconds of silence ends them.
- A failure is logged as `Model request failed` with its type and HTTP status, without the provider's text, because that can repeat part of the key.
- The model library is slow to load, so mock mode never loads it. In remote mode it loads at startup.
- `tests/test_remote_model.py` checks this against a local server. To try the real model once, put `LLM_API_KEY` in `.env`, leave `LLM_MODE=mock`, and run `uv run python -m tests.real_model` from `backend/`.

## Task 4.4 crash recovery notes

- `tests/live_server.py` runs the backend as a real process. `tests/test_outages.py` kills it in the middle of a reply, and `tests/four_chats.py` measures four replies at once. Results are in `RESULTS.md`.
- `services/assistant.py` provides `recover_orphaned_streams` (called on startup from `lifespan` in `main.py`) to transition leftover `MessageStatus.STREAMING` assistant rows to `MessageStatus.INTERRUPTED` with an empty `body`, refresh `case.updated_at` (bumping `version` for `/api/events`), and record `LlmCallStatus.INTERRUPTED` rows while keeping passenger messages intact for `/assistant/retry` or `/request-agent` (`REL-1`, `HAND-4`).
- `recover_stale_case_streams` performs multi-worker-safe defensive recovery under `Case` row locks (`with_for_update`) when reading message history (`services/messages.py`), requesting an agent (`services/cases.py`), or starting/retrying a stream (`services/assistant.py`), targeting only `STREAMING` rows older than `STALE_STREAM_TIMEOUT_SECONDS` while active streams periodically refresh their timestamp (`STREAM_HEARTBEAT_INTERVAL_SECONDS`).
- `stream_assistant` shields `asyncio.CancelledError` and `GeneratorExit` DB cleanup with `anyio.CancelScope(shield=True)` in short `SessionFactory()` sessions, marks mid-stream provider errors (`LLMError`) as `MessageStatus.INTERRUPTED` with `LlmCallStatus.FAILED`, and locks `Case` on completion so `sse("done", ...)` is emitted only when persisted as `MessageStatus.COMPLETE` (otherwise `sse("interrupted", ...)`).

## Task 4.5 summary input notes

- `services/summaries.py` defines `SUMMARY_MAX_INPUT_TOKENS = 180`, `SUMMARY_SYSTEM_PROMPT`, and `build_summary_prompt(messages, *, case_id=None, max_tokens=SUMMARY_MAX_INPUT_TOKENS)` without FastAPI or database dependencies.
- Enforces the `AI-7` and `AGENTS.md` Rule 4 single-case chat-text-only boundary: accepts only chronological `MessageStatus.COMPLETE` non-blank `PASSENGER`, `ASSISTANT`, and `AGENT` chat messages from one case, raises `ValueError` on mixed or foreign `case_id`s, and excludes system messages, incomplete/streaming rows, internal notes, driver reports, and private marks.
- Enforces the `AI-3` and `AI-4` hard `180`-token ceiling via `count_messages_tokens` and `count_text_tokens`: sends the chat as one labelled `user` text, because a real model answers nothing when the last turn is already a reply; keeps short conversations intact, drops repetitive assistant follow-ups before compacting turns, and anchors earliest item details, middle correction/color turns (newest first), and latest turns with clause/span-safe trimming so both earliest details and corrections anywhere in long Persian or English chats are preserved.

## Task 4.6 summary service and endpoint notes

- `api/routes/summaries.py` (mounted in `api/router.py`) exposes agent-only endpoints protected by `CurrentAgent` (`AI-7`, returning `403` for passengers and `401` when unauthenticated):
  - `GET /api/cases/{case_id}/summary` returns `SummaryRead | None` (`200 null` when the case exists with no summary yet, `404` when the case does not exist).
  - `POST /api/cases/{case_id}/summaries` creates and populates a new `CaseSummary` row (`201`) without injecting `SessionDep`, so no database connection is held open during the model call.
  - `POST /api/cases/{case_id}/summaries/{summary_id}/approve` saves agent edits (`SummaryApprove`) and sets `SummaryStatus.APPROVED`.
  - `POST /api/cases/{case_id}/summaries/{summary_id}/reject` sets `SummaryStatus.REJECTED`.
- `services/summaries.py` runs `generate_summary` in three short phases: (1) a short `SessionFactory()` session validates the case, builds `build_summary_prompt` from complete chat messages only, records `last_message_id`, and commits a `SummaryStatus.PENDING` row; (2) `provider.complete(prompt)` runs outside any DB session while measuring latency; (3) a short `SessionFactory()` session locks `Case` then `CaseSummary` (`with_for_update()`) and writes `READY` (or `FAILED` on `LLMError`, `AI-8`) **only if** `summary.status == SummaryStatus.PENDING` so a late model reply never overwrites an already-approved or rejected summary (`AI-6`), while recording `LlmCall(purpose=LlmPurpose.SUMMARY)` and structured `app.services.summaries` logs (`OBS-1`).
- `SummaryRead` exposes `latest_message_id` and `is_outdated` (`AI-5`), computed from the latest `MessageStatus.COMPLETE` `PASSENGER` or `AGENT` message (`latest_message_id > summary.last_message_id`); `approve_summary` and `reject_summary` lock `Case` and `CaseSummary`, return `404` for mismatched `case_id`, and raise `409 ConflictError` on invalid transitions (such as approving an outdated, rejected, or failed summary, or rejecting a failed or already-rejected summary).
- On model outages (`LLMError` or empty model output, `AI-8`), `generate_summary` marks the `PENDING` row `SummaryStatus.FAILED`, logs `LlmCallStatus.FAILED`, and returns the failed `SummaryRead` cleanly without blocking case, message, or agent operations.

## Task 4.7 panel summary box notes

- `frontend/src/lib/types.ts` defines `SummaryStatus`, `Summary` (matching `SummaryRead` field-for-field), and `SummaryApprovePayload` (matching `SummaryApprove`), while keeping summary types and UI strictly out of `Passenger.tsx` (`AI-7`).
- `frontend/src/features/panel/SummaryBox.tsx` and `frontend/src/features/panel/summaryLogic.ts` (integrated into `Panel.tsx` and styled with logical CSS properties in `frontend/src/style.css`) implement the support-panel summary workflow via `src/lib/api.ts`:
  - Fetches `GET /api/cases/{case_id}/summary` on case open and live `case_update` SSE refreshes with case-ID and request-sequence guards so stale responses from previously selected cases never overwrite the active case, and resets cleanly when switching cases or queues.
  - Supports one-click generation (`POST /api/cases/{case_id}/summaries`, `AI-2`), editable Persian `<label>` + `<textarea>` fields for `item_details`, `unclear_points`, and `suggested_question`, and `approve` / `reject` actions (`AI-6`) while protecting dirty agent edits and already approved summaries from live refreshes or late generation replies.
  - Detects outdated summaries (`AI-5`) from both `summary.is_outdated` and newer `passenger` / `agent` messages (`m.id > summary.last_message_id`), warning the agent and disabling approval until regenerated.
  - Renders distinct loading, empty, status badge, error, and non-blocking model-outage states (`PANEL-4`, `AI-8`) with retry controls inside the summary box so claim, transfer, passenger replies, and internal notes continue working normally.

## Live updates

Every open page shows changes within 2 seconds, without a refresh (PANEL-5, RES-3).

- `/api/events` sends `case_update` for a changed case. Agents also get `items_update` when an item, report or reservation changes, because a merge or a correction changes no case. Passengers never get it.
- `updated_at` is the time a transaction began, so a change that waited for a lock appears late with an old time. Each poll looks 10 seconds back and skips versions it already sent.
- `lib/liveUpdates.ts` is the only listener, used by the passenger chat, the panel and the items page. It reconnects after 1 to 5 seconds, treats 25 seconds of silence as a dead connection, and stops when the session ends. The page reloads its data after every connection, because updates sent while it was offline are not repeated.
- Refreshes never overlap. A live refresh keeps drafts, errors and the current list on screen.
- On the items page, the open item stays open even when it no longer fits the filter. If the selected case is transferred or closed, the selection is cleared rather than moved to another case, so a typed reason can't be sent for the wrong one.

## Late responses

An answer that was read before a transfer can arrive after it and still name the previous agent (CON-1).

- `Panel.tsx` keeps the newest version seen of each case. Every case from the server passes through `newest()`, so an older answer changes neither the list nor the open case. Messages and notes have no version, so only the latest request for them is used.
- The reply box stays visible when the case belongs to someone else. The draft is kept, Send is disabled, and a notice names the current agent. The backend still rejects the previous agent with `403` (CON-2).
- The test delay is not part of the app. `backend/tests/slow_app.py` wraps the real app and holds agents' case list and case detail for 3 seconds after the app has answered, so the answer is really old when it leaves.

To repeat test T12:

1. Stop the backend. From `backend/`, start it with `uvicorn tests.slow_app:app` instead of `uvicorn app.main:app`.
2. Log in as Sara and Amir in two separate browsers. As Sara, open one of her cases and type a reply without sending it.
3. Select the case again in the list, and transfer it to Amir within 3 seconds.
4. Wait 5 seconds. Sara's page must keep showing Amir, with her draft visible and Send disabled. Amir can reply.
5. Start the backend normally again.

## Frontend session, pages and drafts

- `features/auth/useSession.ts` owns the login state. Only a `401` for the current token ends the session. When the server can't be reached, the token is kept and the user can retry.
- `lib/api.ts` turns error codes into Persian text. The backend's `message` is for developers and is not shown.
- Passenger pages live in the URL hash (`app/route.ts`): `#/trips`, `#/reports`, `#/reports/<case ID>` and `#/reports/new/<trip ID>`. After an expired session, the same user returns to the same page; a different user starts at the trips page.
- Drafts are in `localStorage`, keyed by user and case, or by user alone for a report that is not submitted yet. Logging out keeps them for that account.
