# AGENTS.md

Telltale is a lost-and-found app for ride passengers: a passenger reports an item in chat, an AI assistant asks follow-ups, and a support agent reserves and returns the item. FastAPI and PostgreSQL in `backend/`, React in `frontend/`.

## Read first

- `docs/requirements.md`: what to build, with stable IDs such as `RES-3`
- `docs/architecture.md`: which layer owns what, and what exists so far
- `backend/AGENTS.md` or `frontend/AGENTS.md` before editing in that folder

## Rules that must always hold

1. One physical item has at most one active reservation, and none after delivery.
2. Only the assigned agent can reply, reserve, cancel, deliver or close. The backend checks this on every request.
3. Internal notes, private marks, summaries and reserve or cancel reasons never reach a passenger.
4. The model receives only the chat text of the case in question.
5. Repeating a request with the same client ID has no second effect.
6. A partial assistant reply is never shown or stored as complete.

## Working here

- Build only what was asked. Many files are placeholders on purpose, so don't fill them in unasked.
- Put code in the layer that owns it. If no layer fits, ask before adding one.
- Work from a requirement ID. If the requirement is unclear, ask instead of guessing.
- Update the docs in the same change when behaviour or design changes.
- Never commit `.env`, keys, `.venv` or `node_modules`. Add new settings to `.env.example`.
- Write code, comments and docs in English. UI text is Persian.
- Report only checks you ran, and include failures.
