"""tools.py - the agent's hands: the database, and the only things the agent can DO.

Four parts:

  1. The database     - its tables (also shown to the model as "metadata") and how to open it
  2. The read tool    - run_sql_query: the model writes its own SELECT queries
  3. The write tools  - create_meeting, update_meeting, cancel_meeting
  4. The tool menu    - what the model is told about each tool, and run_tool

On purpose, the write tools check NOTHING: not whether people exist, not whether times
overlap, not whether a time is in the past. The model does all of those checks itself, by
reading the database first (see the rules in agent.py). The code only makes sure that:
  - a read can never change anything (the database is opened read-only for reads), and
  - a write is all-or-nothing (a meeting is never half-saved).
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # read the settings in the .env file

DB_FILE = Path(os.getenv("CALENDAR_DB", "calendar.db"))
CURRENT_USER_EMAIL = os.getenv("CURRENT_USER_EMAIL", "john.doe@example.com")  # who is using the app
MAX_ROWS = 50  # the most rows one query sends back, so one query can't flood the model


# =====================================================================
# 1. The database
# =====================================================================
#
# This text creates the tables, AND it is shown to the model as the database's "metadata",
# so the model knows exactly which tables and columns it can query. One text, two jobs.

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    email      TEXT PRIMARY KEY,     -- e.g. 'sam.wilson@example.com'
    full_name  TEXT NOT NULL         -- e.g. 'Sam Wilson'
);

CREATE TABLE IF NOT EXISTS meetings (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT NOT NULL,
    organizer_email  TEXT NOT NULL,  -- the users.email of the person who booked it
    start_at         TEXT NOT NULL,  -- 'YYYY-MM-DD HH:MM', e.g. '2026-12-08 15:00'
    end_at           TEXT NOT NULL   -- same format
);

CREATE TABLE IF NOT EXISTS meeting_participants (
    meeting_id  INTEGER NOT NULL,    -- a meetings.id
    user_email  TEXT NOT NULL,       -- a users.email (the organizer is not listed here)
    PRIMARY KEY (meeting_id, user_email)
);
"""

# The registered users: the only people who can organize or attend a meeting.
USERS = [
    ("john.doe@example.com", "John Doe"),
    ("sam.wilson@example.com", "Sam Wilson"),
    ("priya.sharma@example.com", "Priya Sharma"),
    ("arjun.mehta@example.com", "Arjun Mehta"),
    ("neha.gupta@example.com", "Neha Gupta"),
]


@contextmanager
def open_database(read_only: bool = False):
    """Open the database for the lines inside a `with` block, and always close it after.

    Writes are all-or-nothing: if anything fails inside the block, every change is undone.
    read_only=True opens it so that it physically cannot be changed.
    """
    mode = "ro" if read_only else "rwc"  # ro = read only; rwc = read, write, create if missing
    connection = sqlite3.connect(f"file:{DB_FILE}?mode={mode}", uri=True)
    connection.row_factory = sqlite3.Row  # lets us read a column by its name: row["title"]
    try:
        with connection:  # save everything at the end, or undo everything on an error
            yield connection
    finally:
        connection.close()


def create_database() -> None:
    """Create the tables and the registered users, if they are not there yet. Safe to repeat."""
    with open_database() as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT OR IGNORE INTO users (email, full_name) VALUES (?, ?)", USERS)


def now() -> datetime:
    """The time right now, to the minute. Tests and evals replace this with a fixed time."""
    return datetime.now().replace(second=0, microsecond=0)


def upcoming_meetings() -> list[dict]:
    """For the app's sidebar (not for the model): every meeting that has not ended yet."""
    with open_database(read_only=True) as db:
        rows = db.execute(
            """
            SELECT m.id, m.title, m.start_at, m.end_at, m.organizer_email,
                   (SELECT group_concat(p.user_email, ', ') FROM meeting_participants p
                    WHERE p.meeting_id = m.id) AS participants
            FROM meetings m
            WHERE m.end_at > ?
            ORDER BY m.start_at
            """,
            (now().strftime("%Y-%m-%d %H:%M"),),
        ).fetchall()
    return [dict(row) for row in rows]


# =====================================================================
# 2. The read tool: the model writes its own SQL
# =====================================================================


def run_sql_query(sql: str) -> str:
    """Run one SELECT query that the model wrote, and give back the rows as JSON text."""
    with open_database(read_only=True) as db:
        rows = db.execute(sql).fetchmany(MAX_ROWS)
    if not rows:
        return "No rows."
    return json.dumps([dict(row) for row in rows], indent=1)


# =====================================================================
# 3. The write tools: they write exactly what the model sends, and check nothing
# =====================================================================


def create_meeting(title: str, start_at: str, end_at: str, participant_emails: list[str]) -> str:
    """Save a new meeting. The organizer is always the current user."""
    with open_database() as db:
        new_row = db.execute(
            "INSERT INTO meetings (title, organizer_email, start_at, end_at) VALUES (?, ?, ?, ?)",
            (title, CURRENT_USER_EMAIL, start_at, end_at),
        )
        meeting_id = new_row.lastrowid  # the ID number the database gave the new meeting
        db.executemany(
            "INSERT INTO meeting_participants (meeting_id, user_email) VALUES (?, ?)",
            [(meeting_id, email) for email in participant_emails],
        )
    return f"Created meeting #{meeting_id}: {title}, {start_at} to {end_at}, with: {participant_emails or 'nobody else'}."


def update_meeting(meeting_id: int, title: str, start_at: str, end_at: str, participant_emails: list[str]) -> str:
    """Replace a meeting's details and its participant list with the new version."""
    with open_database() as db:
        changed = db.execute(
            "UPDATE meetings SET title = ?, start_at = ?, end_at = ? WHERE id = ?",
            (title, start_at, end_at, meeting_id),
        ).rowcount  # how many meetings were changed: 1, or 0 if that ID does not exist
        if changed == 0:
            return f"ERROR: there is no meeting #{meeting_id}. Nothing was changed."
        db.execute("DELETE FROM meeting_participants WHERE meeting_id = ?", (meeting_id,))
        db.executemany(
            "INSERT INTO meeting_participants (meeting_id, user_email) VALUES (?, ?)",
            [(meeting_id, email) for email in participant_emails],
        )
    return f"Updated meeting #{meeting_id}: {title}, {start_at} to {end_at}, with: {participant_emails or 'nobody else'}."


def cancel_meeting(meeting_id: int) -> str:
    """Delete a meeting and its participant list."""
    with open_database() as db:
        deleted = db.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,)).rowcount
        db.execute("DELETE FROM meeting_participants WHERE meeting_id = ?", (meeting_id,))
    if deleted == 0:
        return f"ERROR: there is no meeting #{meeting_id}. Nothing was cancelled."
    return f"Cancelled meeting #{meeting_id}."


# =====================================================================
# 4. The tool menu: what the model is told about each tool
# =====================================================================
#
# The model never sees our Python code. It only sees this "menu": each tool's name, what
# it is for, and what to fill in. This is the standard format OpenAI-style APIs use.

TIME = {"type": "string", "description": "A time written exactly like '2026-12-08 15:00'."}
PEOPLE = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Emails of the OTHER people attending (not the organizer). Empty list if none.",
}

TOOL_MENU = [
    {
        "type": "function",
        "function": {
            "name": "run_sql_query",
            "description": "Read the calendar database. Runs one SQLite SELECT query and returns the rows.",
            "parameters": {
                "type": "object",
                "properties": {"sql": {"type": "string", "description": "One SELECT query."}},
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_meeting",
            "description": "Save a new meeting organized by the current user. Run every check first: this tool checks nothing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "A short title, e.g. 'Call with Sam'."},
                    "start_at": TIME,
                    "end_at": TIME,
                    "participant_emails": PEOPLE,
                },
                "required": ["title", "start_at", "end_at", "participant_emails"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_meeting",
            "description": "Replace a meeting with a new version. Send ALL the details, changed or not. Run every check first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "meeting_id": {"type": "integer", "description": "The meeting's id."},
                    "title": {"type": "string", "description": "The title (new or unchanged)."},
                    "start_at": TIME,
                    "end_at": TIME,
                    "participant_emails": PEOPLE,
                },
                "required": ["meeting_id", "title", "start_at", "end_at", "participant_emails"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_meeting",
            "description": "Delete a meeting. Run every check first.",
            "parameters": {
                "type": "object",
                "properties": {"meeting_id": {"type": "integer", "description": "The meeting's id."}},
                "required": ["meeting_id"],
            },
        },
    },
]

# The name the model uses -> the Python function that does the work.
TOOLS = {
    "run_sql_query": run_sql_query,
    "create_meeting": create_meeting,
    "update_meeting": update_meeting,
    "cancel_meeting": cancel_meeting,
}


def run_tool(name: str, arguments_json: str) -> str:
    """Run the tool the model asked for. Any problem becomes an ERROR line, never a crash.

    The model sends its arguments as JSON text, e.g. '{"meeting_id": 3}'.
    """
    if name not in TOOLS:
        return f"ERROR: there is no tool called '{name}'."
    try:
        return TOOLS[name](**json.loads(arguments_json or "{}"))
    except (json.JSONDecodeError, TypeError) as problem:  # broken JSON, or wrong arguments
        return f"ERROR: the arguments for {name} were wrong ({problem}). Nothing was changed."
    except sqlite3.Error as problem:  # e.g. a typo in the SQL, or a write in the read tool
        return f"ERROR from the database: {problem}. Nothing was changed."


# Run this file on its own to create the database:   python tools.py
if __name__ == "__main__":
    create_database()
    print(f"Database ready: {DB_FILE} ({len(USERS)} registered users)")
