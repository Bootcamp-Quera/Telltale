# Results

Measured on 2026-12-30 with Python 3.12.15, PostgreSQL 17.12 and the mock model, which sends one chunk per second for four seconds. No internet or API key is needed.

## Four chats at once (T11)

**Steps:** a message is sent in each of the four seeded chats (two per passenger), and four replies stream together. After all four have received their first chunk, an agent opens another case and saves a note.

**Expected:** the agent finishes before any of the replies ends, the note is saved once, and each message is only in its own chat.

With PostgreSQL running, from `backend/`:

```bash
uv run python -m tests.four_chats
```

The script starts the real backend on the test database, which it deletes and creates again.

**Actual output:**

| Chat | First chunk (s) | Total (s) | Model requests | Input tokens | Output tokens |
|---|---|---|---|---|---|
| C-1 | 1.16 | 4.29 | 1 | 218 | 74 |
| C-2 | 1.16 | 4.29 | 1 | 219 | 59 |
| C-3 | 1.16 | 4.29 | 1 | 217 | 59 |
| C-4 | 1.16 | 4.29 | 1 | 216 | 74 |

| Agent action during the four replies | Took (ms) | Finished at (s) |
|---|---|---|
| Open C-5 | 26 | 1.19 |
| Save a note | 45 | 1.23 |
| The first of the four replies ends | | 4.29 |

```text
PASS  Four chats ran
PASS  All four replies were still streaming when the note was saved
PASS  Opening the case and saving the note took less than a second
PASS  Every reply is complete
PASS  Each chat made one model request
PASS  The note is there once
PASS  Each message is only in its own chat
PASS  The server logged each model request
```

Times are measured by the client and include saving the message. Tokens are counted as in AI-4 and include the system prompt. The backend also logs one `llm_call` line per model request, with the same numbers per chat.

## Outages in the middle of a reply

From `backend/`:

```bash
uv run python -m pytest tests/test_outages.py
```

| Test | Steps | Expected | Actual |
|---|---|---|---|
| Model down | The model fails after its second chunk, then works again | The report is kept, the reply is marked incomplete, and the passenger can retry or ask for an agent | Passed |
| Backend down | The backend process is killed after the second chunk, then started again | The same, and the unfinished text was never stored | Passed |

The same two outages were also tried in the browser on 2026-12-30. The passenger saw their message, «پاسخ ناقص» on the reply, and the buttons «تلاش دوباره» and «درخواست کارشناس». After the backend came back, the page reconnected by itself, and a retry gave a complete reply.

## Real model (LLM-1)

Tried on 2026-12-30 with `deepseek-v4.1-flash` on AvalAI, using made-up text. The project then stayed in mock mode, which needs no key.

**Steps:** put `LLM_API_KEY` in `.env`, leave `LLM_MODE=mock`, and run from `backend/`:

```bash
uv run python -m tests.real_model
```

**Expected:** a complete reply that doesn't ask about the colour the passenger already gave, and a summary with item details, unclear points and a suggested question.

**Actual output:**

| Request | First chunk (s) | Total (s) | Input tokens | Output tokens | Result |
|---|---|---|---|---|---|
| Chat reply | 1.74 | 1.85 | 192 | 160 | Passed |
| Summary | | 1.47 | 170 | 314 | Passed |

> **Passenger:** رنگش قهوه‌ای بود، ولی مدلش را یادم نیست.
>
> **Assistant:** لطفاً بفرمایید کیف پول چه نشانه یا محتوای مشخصی داشت، و حدوداً کجای ماشین جا ماند؟

Tokens here are the provider's own count, which also includes the model's hidden reasoning.

The first try failed: the summary came back empty, because the chat was sent as turns that ended with the assistant's reply. It is now sent as one text. The chat and the summary box were also tried in the browser with the real model.
