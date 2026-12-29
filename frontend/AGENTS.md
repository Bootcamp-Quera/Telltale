# Frontend: AGENTS.md

React, TypeScript, Tailwind CSS. The root `AGENTS.md` applies too. Only the folders exist so far.

## Structure

| Folder                 | Holds                                         | Must not                    |
| ---------------------- | --------------------------------------------- | --------------------------- |
| `src/app/`             | Routes, login guard, app setup                | Hold feature logic          |
| `src/features/<name>/` | One feature's components, hooks and API calls | Import from another feature |
| `src/components/`      | UI used by at least two features              | Call the API                |
| `src/lib/`             | API client, SSE reader, helpers               | Contain UI                  |

Features: `auth`, `trips`, `chat`, `panel`, `items`.

## Data from the server

- Every request goes through one API client in `src/lib/`.
- Ignore a case response whose `version` is lower than the one on screen.
- Create the client UUID once per user action and reuse it on every retry.
- No response means the result is unknown. Offer a retry, and don't say the action failed.
- The backend decides permissions. Hiding or disabling a button is only a convenience.

## Behaviour to keep

- Drafts survive refreshes, reassignment, errors and login expiry. Store them per user and case.
- Loading, empty and error are three separate states.
- Notes and passenger replies use separate, clearly labelled inputs.
- Enter sends, Shift+Enter adds a line, and Send is disabled when the text is empty.
- Mark an interrupted assistant reply as incomplete and offer a retry.
- Render Markdown without raw HTML. Never use `dangerouslySetInnerHTML`.

## UI and TypeScript

- Persian text, right-to-left. Use logical classes (`ms-`, `pe-`, `text-start`), not left or right.
- Use real buttons and labels, and keep everything usable by keyboard.
- Strict mode, no `any`. API types match the backend schemas field for field.
