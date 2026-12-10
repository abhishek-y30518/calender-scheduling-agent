# Calendar Scheduling Agent

An AI agent that books, lists, moves and cancels meetings in a local SQLite database, from
plain English such as *"Book a 30-min call with Sam tomorrow at 3pm"*.

**In scope:** book, list, move and cancel meetings between registered users, stored in a
local database. Every chat is saved as a JSON file.
**Out of scope:** Google/Outlook, recurring meetings, multiple time zones.
The agent says so politely if asked.

## Project layout

```
calendar_agent/              the installable package (the app itself)
├── agent.py                 the brain: the model, the instructions, the agent loop
├── tools.py                 the hands: the database + 1 read tool and 3 write tools
└── web/                     the two web faces for the same core
    ├── server.py            FastAPI: a JSON API plus the page in static/
    ├── app.py               Streamlit: one script that is both page and logic
    └── static/              index.html, style.css, app.js (no build step)
db/
└── create_db.sql            the database creation script, in plain SQL
tests/                       our-code tests (no AI, free, under a second)
├── test_tools.py
└── test_server.py
evals/
└── evals.py                 the exam: real-AI cases for every rule
pyproject.toml               package metadata, dependencies and pytest config
requirements.txt             installs the package (editable) with its dev extras
calendar.db                  the meetings (created on first run; git-ignored)
chat_history/*.json          one file per chat (created on first run; git-ignored)
```

| Part | Job |
|---|---|
| `calendar_agent/tools.py` | **The hands.** The database (3 tables, 5 registered users), 1 read tool and 3 write tools. No AI, and **no calendar rules** |
| `calendar_agent/agent.py` | **The brain.** The model, the instructions (today, a 14-day calendar, the database tables, every rule) and the agent loop |
| `calendar_agent/web/app.py` | **The face (Streamlit).** The Streamlit page: chat, tokens, the real meetings. Saves every chat to `chat_history/` |
| `calendar_agent/web/server.py` | **The face (FastAPI).** A small JSON API plus the web page in `static/`. Same agent, same database, same `chat_history/` files |
| `calendar_agent/web/static/` | The FastAPI web page: `index.html`, `style.css`, `app.js`. No build step, no outside libraries |
| `tests/test_tools.py` | **Safety checks.** Tests of our code. No AI, free, under 1 second |
| `tests/test_server.py` | **Web checks.** Tests of the FastAPI server, with a fake agent. No AI, free |
| `evals/evals.py` | **The exam.** 14 cases covering every acceptance criterion and every rule, with a real AI |
| `db/create_db.sql` | **The database creation script**: the 3 tables and the 5 users, in plain SQL |
| `calendar.db` | The meetings: the calendar's data. Created by `python -m calendar_agent.tools` or `db/create_db.sql` |
| `chat_history/*.json` | One file per chat, rewritten after every prompt and every answer |

## The design in one sentence

**The model does all the reading and all the checking; the code only stores what it is told.**

| Who | Does what |
|---|---|
| The model | Reads the database with its **own SQL** (it is shown the tables, the "metadata"). Checks that people exist, that the time is in the future, that nobody is double-booked, and which meeting the user means. Only then calls a write tool |
| `run_sql_query` | Runs the model's `SELECT`. The database is opened **read-only**, so a read can never change anything |
| `create_meeting` / `update_meeting` / `cancel_meeting` | Write exactly what the model sends. **They check nothing.** Each write is all-or-nothing |

This means the **evals are the proof** that the rules hold: every rule is a case in `evals.py`.

## The database

```
users                  meetings                         meeting_participants
-----                  --------                         --------------------
email (key)            id (key)                         meeting_id  -> meetings.id
full_name              title                            user_email  -> users.email
                       organizer_email -> users.email
                       start_at  '2026-12-08 15:00'
                       end_at    '2026-12-08 15:30'
```

The app runs as one user (`CURRENT_USER_EMAIL` in `.env`, default `john.doe@example.com`),
who organizes every meeting they book. Registered users: John Doe, Sam Wilson, Priya
Sharma, Arjun Mehta, Neha Gupta.

## The model

`openai/gpt-oss-120b`, OpenAI's free, open model, run in the cloud on **Groq's free tier**.
It needs `GROQ_API_KEY` in `.env` ([get one free](https://console.groq.com/keys)).
Groq speaks the standard OpenAI-compatible API, so we use the official `openai` library.

## Setup and run

Run every command from the project root.

```bash
python -m venv .venv
source .venv/bin/activate                   # Windows: .venv\Scripts\activate
pip install -r requirements.txt             # installs the calendar_agent package + tools
cp .env.example .env                         # then add your Groq key
python -m calendar_agent.tools               # create calendar.db with its 3 tables and 5 users
streamlit run calendar_agent/web/app.py      # the Streamlit page
# or
uvicorn calendar_agent.web.server:app --reload   # the FastAPI page: open http://127.0.0.1:8000
```

### The FastAPI web page

`uvicorn calendar_agent.web.server:app --reload`, then open <http://127.0.0.1:8000>. What it gives you:

- **Chat** with formatted answers (lists, tables, bold), a typing indicator, and a
  **Try again** button if the model cannot be reached
- **What the agent did** under every answer: lookups and writes as chips; click them to see
  each SQL query, tool arguments and result, plus the tokens used
- **Upcoming meetings** panel grouped by day, refreshed after every answer; a meeting the
  agent just booked or moved flashes green. **Move** and **Cancel** buttons on your own
  meetings fill in the message for you, and you press Enter to confirm
- **Suggestion cards** and **people chips** (tap a person to add their name to your message)
- **Saved chats** in the left panel: open, continue or delete any chat in `chat_history/`
  (the same files the Streamlit page writes)
- Works on a phone (the side panels become drawers), and follows your light or dark theme

The API it uses is documented automatically at <http://127.0.0.1:8000/docs>:

| Endpoint | Does |
|---|---|
| `GET /api/info` | Today, the current user, the model, the registered people |
| `GET /api/meetings` | Every meeting that has not ended, with names |
| `GET /api/chats` | The saved chats, newest first |
| `POST /api/chats` | Start a new chat |
| `GET /api/chats/{id}` / `DELETE /api/chats/{id}` | Read or delete one chat |
| `POST /api/chats/{id}/messages` | Send `{"message": "..."}`, get the agent's answer |

`python -m calendar_agent.tools` is safe to run again: it only adds what is missing and never
deletes a meeting. (The app also runs it on start, so a missing database is created automatically.)

**Or create it with the SQL script**, without Python, using SQLite's own tool:

```bash
sqlite3 calendar.db < db/create_db.sql   # the same 3 tables and 5 users, as plain SQL
```

`db/create_db.sql` is the database creation script in plain SQL, easy to read and to run in any
SQLite tool. It creates exactly what `python -m calendar_agent.tools` creates; a test checks
they never drift apart.

To look inside the database yourself:

```bash
sqlite3 calendar.db ".tables"                          # users  meetings  meeting_participants
sqlite3 calendar.db "SELECT * FROM users;"
sqlite3 calendar.db "SELECT * FROM meetings;"
```

To start again with an empty calendar: delete `calendar.db`, then run `python -m calendar_agent.tools`.

## Tests and evals

```bash
pytest                                       # tests: do the database and the tools work?
python -m evals.evals                        # evals: does the AI check and do the right thing?
```

Both use a throw-away database and a frozen clock (Monday 7 Dec 2026, 09:00).

## How it works

```
 You type a message  ──► saved to chat_history/<chat>.json
        │
        ▼
 ┌──────────────── the agent loop (agent.py, run_agent) ────────────────┐
 │ 1. Send the model: system prompt (today, 14 dates, the tables, the    │
 │    rules) + last 10 chat messages + your message + the tool menu      │
 │ 2. The model replies with EITHER text ─────────────► answer, done     │
 │                          OR "run run_sql_query(SELECT ...)"           │
 │                          OR "run create_meeting(...)" etc.            │
 │ 3. tools.py runs it and returns the rows, or what was written         │
 │ 4. Add the result to the conversation, go back to 1 (max 8 times)     │
 └───────────────────────────────────────────────────────────────────────┘
        │
        ▼
 The answer, its tool calls and tokens  ──► saved to the same JSON file
```

A typical booking: query `users` for "Sam" → query `meetings` for clashes → `create_meeting`.

## Acceptance criteria

| Criterion | Checked by | Eval |
|---|---|---|
| "Book a 30-min call with Sam tomorrow at 3pm" saves the right date and time | the model, with the 14-day list | AC1 (2 cases) |
| "What's on Friday?" lists only Friday's meetings | the model's own `SELECT` | AC2 |
| Overlap returns a conflict message naming the meeting, and saves nothing | the model's clash query | AC3 (2 cases: my meeting, and Sam's) |
| "Cancel the call with Sam" removes it; two matches → lists both, cancels neither | the model | AC4 (3 cases) |
| Booking in the past is rejected | the model | AC5 (2 cases) |
| Only registered users; only the organizer can cancel; moving works | the model | USER (2 cases), MOVE |
| A bare "3" is asked about, not guessed | the model | ASK |

## Eval results

| Model | Score | Tokens for all 14 cases |
|---|---|---|
| `openai/gpt-oss-120b` (Groq) | 14/14 (a second run passed all 8 cases it reached before the daily token limit) | 71,666 |

Tokens went up from 18,933 (first version, 11 cases) because the model now does more
steps per request: it reads the database before every write.

## Challenges and how they were solved

| Challenge | Fix |
|---|---|
| Earlier versions were hard to explain (a custom 845-line form-filling agent, then 8 files) | Cut to the stated scope; standard tool-calling loop; hands / brain / face files |
| The model asked "which day?" instead of trying to cancel, so it never listed both matches | Clear rule in the prompt: if words match more than one meeting, list all and ask |
| 60 lines of date and time parsing were the hardest code to explain | A 14-day calendar in the instructions: the model looks dates up instead of calculating |
| With two Fridays in that list, the model asked "which Friday?" | One line: a weekday on its own means the soonest one |
| Letting the model write SQL means it could try to change data through the "read" tool | The read tool opens the database read-only, so it physically cannot write |
| `qwen/qwen3.8-27b` produced garbled tool calls | Left out; the evals told us which model to trust |
| Gemma 4 E4B could not run for free here (needs ~16 GB; Hugging Face hosts it only on paid providers) | Kept one free model, GPT-OSS 120B on Groq |

## Known limits / next steps

- Because the write tools check nothing, a model mistake would be saved. The evals are the
  safety net; run them after every prompt or model change.
- Every request costs more tokens than before (more reading steps). Groq's free tier allows
  200,000 tokens a day, and one full eval run uses about 72,000, so at most two runs a day.
- "next Friday" means the soonest Friday. Dates more than 14 days away need the actual date.
- Saved chats are not loaded back into the app yet.
