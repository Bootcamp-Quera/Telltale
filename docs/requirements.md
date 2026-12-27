# Telltale: requirements

Source of truth: the course brief, *پروژه اول.pdf* ("یک وسیله، دو مسافر", 19 pages). `(p. N)` is the page a requirement comes from. If this file and the PDF disagree, the PDF wins and this file gets fixed.

IDs are stable. Use them in commits, tests and `RESULTS.md`.

## 1. The product

Passengers report items left in a car through a chat. An AI assistant asks follow-up questions. A support agent takes over the case, phones the driver, records the found item, compares it with passenger reports, reserves it for one passenger, and records delivery.

The central problem: two agents working on two cases must never both reserve the same physical item (p. 1).

| Role | Can do |
|---|---|
| Passenger | See own trips and cases, report an item, chat, ask for an agent |
| Support agent | Work the queues, accept and transfer cases, write notes, manage found items, reserve, cancel, deliver, close |
| Driver | No account. The agent enters what the driver says on the phone |

**Out of scope (p. 3):** public sign-up, a driver app, in-app phone calls.

## 2. Functional requirements

### Accounts and access (p. 3)

- **AUTH-1** Log in with username and password, and log out. Store only a password hash.
- **AUTH-2** Check identity and role from a JWT on every request.
- **AUTH-3** Changing an ID in the URL or body must not let a passenger read others' messages, report on others' trips, or use agent features.
- **AUTH-4** On token expiry, ask the user to log in again. Keep the message draft, for that account only.
- **AUTH-5** One command seeds two passengers, two agents and trips: passenger 1 left the shared car at 19:24, passenger 2 at 19:51. Each passenger also has a second trip in a different car. For PERF-1, also seed four independent chats and one separate case.

### Passenger chat (p. 4)

- **CHAT-1** Pick a trip and item type, write a short description, get a tracking code. The description is the first chat message.
- **CHAT-2** Return to each case's chat from the trip list.
- **CHAT-3** On opening a chat, show whether the last message was saved, the case status, and whether the assistant or an agent is answering.
- **CHAT-4** Stream assistant replies over SSE. The passenger can stop the stream, retry after an error, or request an agent mid-reply.
- **CHAT-5** Render Markdown without executing HTML in messages.
- **CHAT-6** Enter sends, Shift+Enter adds a line, and Send is disabled when the box is empty.

### Support panel (p. 4)

- **PANEL-1** Three lists: waiting for an agent, my cases, closed.
- **PANEL-2** Search by tracking code and filter by item type.
- **PANEL-3** Any agent can write internal notes on a case. Notes and passenger replies use separate input boxes.
- **PANEL-4** Distinct loading, empty and error states.
- **PANEL-5** New messages and assignee changes appear in every open browser within 2 seconds, without a refresh and without losing drafts.

### Handover to an agent (p. 5)

- **HAND-1** A request for an agent moves the case to the waiting list.
- **HAND-2** When two agents accept at once, exactly one becomes the assignee.
- **HAND-3** Assigning the agent stops the assistant stream. Merely opening the chat does not.
- **HAND-4** A partial reply is never stored as a complete one.
- **HAND-5** Only the assignee can reply. The backend rejects anyone else, and the panel shows why and keeps the draft.

### Message delivery (p. 5)

- **MSG-1** Resending with the same message ID stores one message and makes one model call.
- **MSG-2** The same text with a new ID is a new message.
- **MSG-3** If the message was saved and only the stream broke, retry gets a new reply without saving the question again.

### Found items (p. 6)

- **ITEM-1** During the driver call, record the car, item type, where and when it was found, and a private mark. Each driver report gets its own tracking code. Resending with the same client ID creates one report.
- **ITEM-2** Search by code, filter by car, item type and status, and correct mistakes.
- **ITEM-3** The item page lists similar passenger reports with trip time, car, the passenger's description, and why each one matched. Editing the item refreshes the matches.
- **ITEM-4** Keep an item even when nothing matches.
- **ITEM-5** The private mark is visible in the support panel only. Never send it to a passenger or the model.

### Reservation and delivery (p. 7)

- **RES-1** Item states: available → reserved → delivered. Cancelling returns it to available. Delivered is final.
- **RES-2** Reserving and cancelling both require a reason. Agents can reserve only for a case assigned to them.
- **RES-3** When two agents reserve the same item at once, exactly one succeeds. Both panels show the result, and the other case stays open.
- **RES-4** A repeated cancel request must not affect a newer reservation.
- **RES-5** Passengers see only the outcome in their own chat. Reasons stay in the panel.
- **RES-6** Transferring a case keeps its reservation and history. From then on only the new assignee can reply, reserve, cancel, deliver or close.
- **RES-7** Delivery needs an active reservation, closes the case, and posts the result in the chat. A double click records it once.
- **RES-8** Closing without delivery requires a reason and cancels the reservation.
- **RES-9** History survives restarts and shows the time and agent for every reservation, cancellation, transfer and delivery, with reasons for reserve and cancel.

### Assistant and summaries (p. 8)

- **AI-1** The assistant asks only about details the passenger has not given.
- **AI-2** One click gives the agent a summary with item details, unclear points and a suggested next question.
- **AI-3** The whole summary input, system prompt included, is at most 180 tokens, even for longer chats. After a correction, the input must still hold the early detail (the strap) and the new colour.
- **AI-4** Token count: `ceil(len(word) / 4)` per word, 1 per punctuation mark, 4 per message, 3 per request.
- **AI-5** If a message arrives during or after summarising, mark the summary outdated or drop it. The agent must see the new message before reserving.
- **AI-6** The agent can edit and approve, or reject. A late model reply never overwrites an edited summary.
- **AI-7** Summaries appear only in the panel. The model sees only that case's chat text, never notes or driver reports.
- **AI-8** If the model is down, agents keep working from the chat.

### Duplicate driver reports (p. 10)

- **DUP-1** An agent confirms that two codes are the same item. Either code then shows the same item, reservation status and history of both reports.
- **DUP-2** Similar looks alone never merge reports. The other car's item stays separate.
- **DUP-3** After a merge, a reservation sent from a stale page for the second code is rejected, and the first reservation stands.
- **DUP-4** If both items are reserved for different cases, refuse the merge until a responsible agent cancels one. Show the reason.

### Consistency (p. 11–12)

- **CON-1** A late, older response must not bring back the previous assignee or re-enable their Send button. Their draft stays.
- **CON-2** The backend rejects the previous assignee even with a valid token.
- **CON-3** A failure during delivery leaves nothing behind: item still reserved, case open, no history entry, no message.
- **CON-4** If delivery commits but the response is lost, resending gives one delivery and one chat message.

## 3. Non-functional requirements

- **PERF-1** With four assistant streams running, opening another case and saving a note both finish before the streams end. The note appears once (p. 9).
- **REL-1** If the model or backend dies mid-stream, the passenger's report survives, the partial reply is marked incomplete, and the passenger can retry or ask for an agent (p. 9).
- **OBS-1** Per chat, log time to first chunk, total time, request count, and input and output tokens (p. 9).
- **LLM-1** Use an OpenAI-compatible API configured by environment variables (p. 9, 16–18).
- **LLM-2** Mock mode replaces only the model, with a Python function that sends one chunk per second for four seconds and can break after the second chunk. The API and PostgreSQL stay real (p. 9).
- **LLM-3** Tests run without internet or an API key (p. 9).
- **DOC-1** Keep FastAPI's automatic docs enabled (p. 2).
- **GEN-1** The app must work with new data, for example a lost bag on another trip taken all the way to delivery (p. 2).

**Required stack (p. 14):** React, TypeScript, Tailwind · FastAPI, Pydantic · PostgreSQL, SQLAlchemy Async, Alembic · `openai` or `httpx`.

## 4. Required tests

Pytest tests send requests to the API and check the database. Only the model is mocked (p. 13).

| Test | Scenario | Covers |
|---|---|---|
| T1 | Passenger 1 tries to read passenger 2's case, read notes, accept a case | AUTH-3 |
| T2 | Same message ID twice, then a new ID | MSG-1, MSG-2 |
| T3 | Two agents accept at once, then both reply | HAND-2, HAND-5 |
| T4 | Agent requested and case accepted mid-stream | HAND-3, HAND-4 |
| T5 | One item reserved at once for two cases | RES-3 |
| T6 | Cancel, reserve for another case, repeat the first cancel | RES-4 |
| T7 | Merge with one reservation, then a stale reserve | DUP-1, DUP-3 |
| T8 | Merge when both are reserved | DUP-4 |
| T9 | Failure mid-delivery, state read from a new connection | CON-3 |
| T10 | Delivery response lost, request repeated | CON-4 |
| T11 | Four concurrent chats (script and results table) | PERF-1, OBS-1 |
| T12 | Late response after a transfer, done by hand in the browser with a 3-second test delay | CON-1, CON-2 |

The two outage tests on p. 9 (model down, backend down) also need recorded results.

## 5. Deliverables (p. 15)

- A ZIP of the full source that runs from an empty database, with no model key, in mock mode. No `.env`, real keys, `.venv` or `node_modules`.
- `README.md`: team names, Python and Node versions, install, migrate, seed and run commands, how to log in, test accounts, turning on mock mode, resetting the test database, the delivery diagram using real module and function names, and one alternative design with a test as evidence.
- `RESULTS.md`: steps, expected result and actual output per scenario, plus the four-chat table.
- `.env.example` without real keys.

The PDF's folder layout is a suggestion. Ours is in [architecture.md](architecture.md).

## 6. Assumptions to confirm

The PDF leaves these open. The foundation follows the choices below.

1. A trip can have more than one case, since a passenger may lose two things.
2. A case has at most one active reservation.
3. Someone else's case returns 404, so its existence is not revealed.
4. After an agent is requested, a reply already streaming may finish until someone accepts, but no new assistant reply starts.
5. Merging requires both reports to name the same car. A wrong car is corrected first.
6. The UI is in Persian and right-to-left.
