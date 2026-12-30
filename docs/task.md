# Telltale: tasks

Who builds what, and in which order. Requirement IDs such as `RES-3` are explained in [requirements.md](requirements.md).

## Owners

| Area | Owner | Tasks |
|---|---|---|
| 1. Accounts and trips (حساب و سفر) | Alireza | 1.1–1.7 |
| 2. Chat and panel (چت و پنل) | Sarina | 2.1–2.10 |
| 3. Found items (وسایل پیداشده) | Mohammad | 3.1–3.8 |
| 4. Assistant (دستیار) | Ali | 4.1–4.7 |
| 5. Software architecture (معماری نرم‌افزار) | Fateme | 5.1–5.4 |
| 6. Tests and delivery (تست و تحویل) | **Not assigned** | 6.1–6.7 |
| 7. Real model (اتصال به مدل) | **Not assigned** | 7.1–7.2 |

BE is backend, FE is frontend.

| Mark | Meaning |
|---|---|
| `[x]` | Finished: code, tests and docs |
| `[~]` | The code is in `main`, but its tests or a manual check are missing |
| `[ ]` | Not finished |

What is left, in order, is under [Remaining work](#remaining-work).

**Depends on** lists the tasks that must be finished before this one can start. A name in brackets means someone else owns that task.

## 1. Accounts and trips: Alireza

| Done | # | Task | Requirements | Depends on |
|---|---|---|---|---|
| [x] | 1.1 | BE: password hashing and JWT | AUTH-1, AUTH-2 | Nothing, can start now |
| [x] | 1.2 | BE: login, current user and role checks | AUTH-1, AUTH-2, AUTH-3 | 1.1 password and JWT |
| [x] | 1.3 | BE: one-command seed data | AUTH-5 | 1.1 password and JWT |
| [x] | 1.4 | BE: the passenger's own trips; car list for agents | AUTH-3, ITEM-1 | 1.2 login and roles |
| [x] | 1.5 | FE: project setup (Vite, Tailwind, right-to-left, API client) | – | Nothing, can start now |
| [~] | 1.6 | FE: login, logout, token expiry and saved drafts | AUTH-1, AUTH-4 | 1.2 login and roles<br>1.5 frontend setup |
| [~] | 1.7 | FE: trips page | CHAT-2 | 1.4 trips API<br>1.6 login page |

## 2. Chat and panel: Sarina

| Done | # | Task | Requirements | Depends on |
|---|---|---|---|---|
| [~] | 2.1 | BE: create and read a case, owner only | CHAT-1, CHAT-2, CHAT-3, AUTH-3 | 1.2 login and roles (Alireza) |
| [~] | 2.2 | BE: save a message once per client ID | MSG-1, MSG-2 | 2.1 create and read a case |
| [~] | 2.3 | BE: stream, stop and retry replies over SSE | CHAT-4, MSG-3, HAND-4 | 2.2 save messages<br>4.1 mock model (Ali) |
| [~] | 2.4 | BE: request an agent; exactly one accepts; the stream stops | HAND-1, HAND-2, HAND-3 | 2.3 streaming |
| [~] | 2.5 | BE: agent replies and internal notes | HAND-5, PANEL-3 | 2.4 agent handover |
| [~] | 2.6 | BE: three case lists, search and filter | PANEL-1, PANEL-2 | 2.4 agent handover |
| [~] | 2.7 | BE: transfer, agent list and case history | RES-6, RES-9 | 2.4 agent handover |
| [~] | 2.8 | FE: report form and passenger chat | CHAT-1 to CHAT-6 | 1.7 trips page (Alireza)<br>2.4 agent handover |
| [~] | 2.9 | FE: support panel | PANEL-1 to PANEL-4, HAND-5 | 1.6 login page (Alireza)<br>2.5 agent replies and notes<br>2.6 case lists<br>2.7 transfer and history |
| [~] | 2.10 | FE: updates in every browser within 2 seconds | PANEL-5 | 2.8 passenger chat<br>2.9 support panel |

## 3. Found items: Mohammad

| Done | # | Task | Requirements | Depends on |
|---|---|---|---|---|
| [~] | 3.1 | BE: create and edit driver reports | ITEM-1, ITEM-2, ITEM-4, ITEM-5 | 1.2 login and roles (Alireza) |
| [~] | 3.2 | BE: search, filters and item status | ITEM-2, RES-1 | 3.1 driver reports |
| [~] | 3.3 | BE: similar passenger reports, with reasons | ITEM-3 | 2.1 create and read a case (Sarina)<br>3.1 driver reports |
| [~] | 3.4 | BE: reserve, safe when two agents click together | RES-1, RES-2, RES-3, RES-5 | 2.4 agent handover (Sarina)<br>3.1 driver reports |
| [~] | 3.5 | BE: cancel, safe when repeated | RES-2, RES-4, RES-5 | 3.4 reserve |
| [~] | 3.6 | BE: deliver, or close without delivery | RES-7, RES-8 | 3.5 cancel |
| [~] | 3.7 | FE: item list, form and comparison page | ITEM-1 to ITEM-5 | 2.9 support panel (Sarina)<br>3.1 driver reports<br>3.2 item search and status<br>3.3 similar reports |
| [~] | 3.8 | FE: reserve, cancel, deliver and close | RES-2, RES-3, RES-7, RES-8 | 3.4 reserve<br>3.5 cancel<br>3.6 deliver or close<br>3.7 item pages |

## 4. Assistant: Ali

| Done | # | Task | Requirements | Depends on |
|---|---|---|---|---|
| [x] | 4.1 | BE: mock model, 4 chunks in 4 seconds, can break after the second | LLM-2, LLM-3 | Nothing, can start now |
| [x] | 4.2 | BE: token counter, and timing and usage log | AI-4, OBS-1 | 2.3 streaming (Sarina) |
| [x] | 4.3 | BE: prompt that asks only for missing details | AI-1 | 2.3 streaming (Sarina) |
| [x] | 4.4 | BE: recovery after a model or backend crash | REL-1, HAND-4 | 2.3 streaming (Sarina) |
| [x] | 4.5 | BE: summary input within 180 tokens | AI-3, AI-7 | 4.2 token counter and log |
| [x] | 4.6 | BE: create, edit, approve, reject and outdate summaries | AI-2, AI-5, AI-6, AI-8 | 2.4 agent handover (Sarina)<br>4.5 summary input |
| [x] | 4.7 | FE: summary box in the panel | AI-2, AI-5, AI-6, AI-7, AI-8 | 2.9 support panel (Sarina)<br>4.6 summaries API |

## 5. Software architecture: Fateme

| Done | # | Task | Requirements | Depends on |
|---|---|---|---|---|
| [x] | 5.1 | BE: merge duplicate reports; refuse if both are reserved | DUP-1 to DUP-4 | 3.5 cancel (Mohammad) |
| [ ] | 5.2 | FE: merge screen | DUP-1, DUP-4 | 3.7 item pages (Mohammad)<br>5.1 merge API |
| [ ] | 5.3 | Ignore late responses after a transfer, with a 3-second test delay | CON-1, CON-2 | 2.7 transfer and history (Sarina)<br>2.10 live updates (Sarina) |
| [~] | 5.4 | BE: prove delivery is all-or-nothing and safe to repeat | CON-3, CON-4 | 3.6 deliver or close (Mohammad) |

## 6. Tests and delivery: not assigned

| Done | # | Task | Covers | Depends on |
|---|---|---|---|---|
| [x] | 6.1 | Pytest setup with a separate test database | LLM-3 | Nothing, can start now |
| [ ] | 6.2 | Six main tests, each written with its feature | T1–T6 | 6.1 Pytest setup<br>2.1–2.5 chat, handover and replies (Sarina)<br>3.4 reserve (Mohammad)<br>3.5 cancel (Mohammad) |
| [ ] | 6.3 | Two merge tests and two delivery-failure tests | T7–T10 | 6.1 Pytest setup<br>5.1 merge API (Fateme)<br>5.4 delivery safety (Fateme) |
| [ ] | 6.4 | Four-chat script and two outage tests | T11, PERF-1, REL-1 | 1.3 seed data (Alireza)<br>2.5 agent replies and notes (Sarina)<br>4.2 token counter and log (Ali)<br>4.4 crash recovery (Ali) |
| [ ] | 6.5 | Manual browser test for late responses | T12 | 5.3 late responses (Fateme) |
| [ ] | 6.6 | `README.md` with the delivery diagram, and `RESULTS.md` | Requirements, section 5 | 6.2–6.5 all tests |
| [ ] | 6.7 | Build the ZIP and run it from an empty database | GEN-1 | All other tasks |

## 7. Real model: not assigned

The OpenRouter and Liara guide is optional, but connecting to an OpenAI-compatible API is required (`LLM-1`).

| Done | # | Task | Requirements | Depends on |
|---|---|---|---|---|
| [~] | 7.1 | BE: connect to an OpenAI-compatible API | LLM-1 | 4.1 mock model (Ali) |
| [ ] | 7.2 | Test with OpenRouter or Liara, then return to mock mode | LLM-1 | 2.8 passenger chat (Sarina)<br>7.1 model API |

## Remaining work

Checked against the code on 2026-12-30. Do the steps in this order. A step is finished when its tests pass and the docs match.

| Done | Step | What to do | Tasks | Requirements |
|---|---|---|---|---|
| [x] | 1 | BE: simultaneous notes and messages on one case must all be saved | 2.2, 2.5 | PANEL-3, MSG-1 |
| [x] | 2 | BE: record report corrections, and return the history of an item | 3.1, 5.1 | RES-9, DUP-1 |
| [x] | 3 | BE: merge two reports; refuse if both are reserved; reject a stale reserve. Tests T7, T8 | 5.1, 6.3 | DUP-1 to DUP-4 |
| [ ] | 4 | FE: merge screen and item history, showing why a merge was refused | 5.2 | DUP-1, DUP-4 |
| [ ] | 5 | FE: reconnect live updates in the passenger chat, and add them to the items page | 2.10, 3.8 | PANEL-5, RES-3 |
| [ ] | 6 | FE and BE: 3-second test delay; the previous agent still sees their draft, with Send disabled. Manual test T12 | 5.3, 6.5 | CON-1, CON-2, HAND-5 |
| [ ] | 7 | Tests T9, T10: failure during delivery, and a repeated delivery | 5.4, 6.3 | CON-3, CON-4 |
| [ ] | 8 | Tests T1–T6: the six main scenarios | 6.2 | Requirements, section 4 |
| [ ] | 9 | Four-chat script with its results table, and the two outage tests | 6.4 | PERF-1, REL-1, OBS-1 |
| [ ] | 10 | Try a real model, then return to mock mode | 7.1, 7.2 | LLM-1 |
| [ ] | 11 | `README.md` (team, versions, delivery diagram, alternative design) and `RESULTS.md` | 6.6 | Requirements, section 5 |
| [ ] | 12 | Build the ZIP and run it from an empty database, with a new lost bag taken to delivery | 6.7 | GEN-1 |

## Who waits for whom

| Waiting | For | Task needed |
|---|---|---|
| Sarina | Alireza | 1.2 to start; 1.6 and 1.7 for the frontend |
| Sarina | Ali | 4.1 before streaming |
| Mohammad | Alireza | 1.2 to start |
| Mohammad | Sarina | 2.1 for matching, 2.4 for reserving, 2.9 for the frontend |
| Ali | Sarina | 2.3 after the mock model, 2.4 for summaries, 2.9 for the summary box |
| Fateme | Mohammad | 3.5 for merging, 3.6 for delivery, 3.7 for the merge screen |
| Fateme | Sarina | 2.7 and 2.10 for late responses |

## Order

1. **Base:** 6.1, 1.1–1.7, 4.1
2. **Chat and handover:** 2.1–2.10, 4.2–4.4. Tasks 3.1–3.3 can run alongside.
3. **Items and reservation:** 3.1–3.8
4. **Hard cases:** 5.1–5.4, 6.3
5. **Summaries and real model:** 4.5–4.7, 7.1–7.2
6. **Delivery:** 6.4–6.7

This was the original order. For what is left, follow [Remaining work](#remaining-work).
