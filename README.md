# Calendar Scheduling Agent

An AI agent that books, lists and cancels meetings in a local SQLite calendar using plain English,
e.g. "Book a 30-min call with Sam tomorrow at 3pm". Built in Python with LangChain, LangGraph,
SQLite and Streamlit.

## Scope
- In scope: book, list and cancel meetings; registered users as participants; relative dates.
- Out of scope: invitations or emails, Google/Outlook, recurring meetings, other time zones,
  adding users. These get "I can't help with that."

## Files
| File | Job |
|---|---|
| `app.py` | Streamlit page, checks, conversation, sidebar |
| `agent.py` | LLM, prompt, tools, quick replies |
| `calendar_db.py` | The only file with SQL: reads and writes the existing tables |
| `config.py` | Settings, including the current user |
| `schema.sql` | The table design (run once only if the tables don't exist) |

## Database
| Table | Columns | Purpose |
|---|---|---|
| `users` | **email** (primary key), full_name | The registered people (master data) |
| `meetings` | **id**, title, organizer_email → users, start_at, end_at, status | One row per meeting |
| `meeting_participants` | **meeting_id** → meetings, **user_email** → users | One row per person per meeting |

## Setup
```bash
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # Mac/Linux: cp .env.example .env, then add your API key
```
Only if the database doesn't exist yet:
```bash
mkdir data
python -c "import sqlite3; sqlite3.connect('data/calendar.db').executescript(open('schema.sql').read())"
```

## Run
```bash
streamlit run app.py
```

## Current user
The app works as `CURRENT_USER_EMAIL` from `.env` (default `john.doe@example.com`).
Change it to any email in the `users` table and restart. An unknown email stops the app with an error.

## How it works
1. **Understand (LLM):** the LLM reads the latest message and fills in a form (action, title, day,
   time, duration, people to add or remove, which meeting). Empty when the user didn't say it.
2. **Check (code):** every person must be in the users table; invented titles, durations and people
   are ignored; missing details are asked for, and the unfinished request is remembered.
3. **Act (code):** book, update, cancel or list. The LLM never touches the database.

## What you can ask
| Request | What happens |
|---|---|
| "Book a 30-min call with Sam tomorrow at 3pm" | Booked straight away (all details given) |
| "Book a meeting with Sam tomorrow" | Asks for the title, start time and duration |
| "Book a call with Sid tomorrow at 3pm for 30 min" | Refused: Sid is not a registered user |
| "Move the call with Sam to 4pm" / "Make #1 one hour" | Time or duration updated |
| "Rename #1 to Budget review" | Title updated |
| "Add Priya to #1" / "Remove Sam from #1" | Participants updated |
| "Cancel the call with Sam" | Cancelled (if several match, lists them and asks) |
| "What's on Friday?" / "What do I have this week?" | Lists your meetings |
| "Never mind" | Drops the unfinished request |

## Rules
- The current user and every participant must be in the `users` table.
- Title, day, start time and duration are required for a booking; missing ones are asked for.
- No bookings in the past. Nobody attending can be double-booked.
- Only the organizer can update or cancel a meeting; if several match, nothing changes.

## Testing
| Request | Expected |
|---|---|
| "Book a 30-min call with Sam tomorrow at 3pm" | Saved; organizer John Doe, participant Sam Wilson |
| "Book a review with Bob tomorrow at 5pm" | Not saved: Bob is not a registered user |
| "Book a sync with Priya tomorrow at 3:15pm" | Not saved: you're already busy |
| "What's on tomorrow?" | Tomorrow's meetings only |
| "Cancel the call with Sam" | Cancelled |
| "Book lunch yesterday at 1pm" | Not saved: in the past |
| CURRENT_USER_EMAIL=bob@example.com | App stops: not in the users table |