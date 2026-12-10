"""test_tools.py - tests for our own code. No real model is used, so they are free and instant.

Run them with:  pytest

Tests check the code: the database, the tools and the loop work. Evals (evals.py) check
the AI: it makes the right checks and the right changes. Both are needed. Because every
calendar rule (no clashes, no past bookings, real users only) is now the model's job, those
rules are tested in evals.py, not here.

Every test gets a fresh database in a temporary folder, and a frozen clock:
it is always Monday 7 December 2026, 09:00, so tomorrow is always Tuesday 2026-12-08.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from openai.types.chat import ChatCompletion

from calendar_agent import agent, tools

MONDAY_9AM = datetime(2026, 12, 7, 9, 0)


@pytest.fixture(autouse=True)
def fresh_database_and_frozen_clock(tmp_path, monkeypatch):
    """Runs before every test: a new database with the registered users, and a clock stuck at Monday 09:00."""
    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "calendar.db")
    monkeypatch.setattr(tools, "now", lambda: MONDAY_9AM)
    tools.create_database()


def read(sql):
    """Read the database the same way the model does, and turn the JSON text back into rows."""
    result = tools.run_tool("run_sql_query", json.dumps({"sql": sql}))
    return [] if result == "No rows." else json.loads(result)


def call(tool_name, **arguments):
    """Call a tool the same way the model does: by name, with JSON arguments."""
    return tools.run_tool(tool_name, json.dumps(arguments))


# ---------------- The database ----------------


def test_the_database_starts_with_the_registered_users_and_no_meetings():
    assert len(read("SELECT * FROM users")) == len(tools.USERS)
    assert read("SELECT * FROM meetings") == []


def test_creating_the_database_twice_is_safe():
    tools.create_database()
    assert len(read("SELECT * FROM users")) == len(tools.USERS)


# ---------------- The read tool ----------------


def test_the_read_tool_cannot_change_anything():
    result = call("run_sql_query", sql="DELETE FROM users")

    assert result.startswith("ERROR")
    assert len(read("SELECT * FROM users")) == len(tools.USERS)


def test_a_bad_query_becomes_an_error_not_a_crash():
    assert call("run_sql_query", sql="SELECT * FROM no_such_table").startswith("ERROR")
    assert call("run_sql_query", sql="SELECT 1; SELECT 2").startswith("ERROR")  # only one query at a time


# ---------------- The write tools: they do exactly what they are told ----------------


def test_create_saves_the_meeting_and_its_participants():
    result = call("create_meeting", title="Call with Sam", start_at="2026-12-08 15:00",
                  end_at="2026-12-08 15:30", participant_emails=["sam.wilson@example.com"])

    assert result.startswith("Created meeting #1")
    assert read("SELECT title, organizer_email, start_at, end_at FROM meetings") == [
        {"title": "Call with Sam", "organizer_email": tools.CURRENT_USER_EMAIL,
         "start_at": "2026-12-08 15:00", "end_at": "2026-12-08 15:30"}
    ]
    assert read("SELECT meeting_id, user_email FROM meeting_participants") == [
        {"meeting_id": 1, "user_email": "sam.wilson@example.com"}
    ]


def test_the_write_tools_check_nothing_on_purpose():
    """A booking in the past is saved: refusing it is the model's job, not the code's."""
    result = call("create_meeting", title="Old", start_at="2020-01-01 10:00",
                  end_at="2020-01-01 11:00", participant_emails=[])

    assert result.startswith("Created")


def test_update_replaces_the_details_and_the_participants():
    call("create_meeting", title="Call with Sam", start_at="2026-12-08 15:00",
         end_at="2026-12-08 15:30", participant_emails=["sam.wilson@example.com"])

    result = call("update_meeting", meeting_id=1, title="Call with Priya", start_at="2026-12-08 16:00",
                  end_at="2026-12-08 16:30", participant_emails=["priya.sharma@example.com"])

    assert result.startswith("Updated meeting #1")
    assert read("SELECT title, start_at FROM meetings") == [{"title": "Call with Priya", "start_at": "2026-12-08 16:00"}]
    assert read("SELECT user_email FROM meeting_participants") == [{"user_email": "priya.sharma@example.com"}]


def test_cancel_deletes_the_meeting_and_its_participants():
    call("create_meeting", title="Call with Sam", start_at="2026-12-08 15:00",
         end_at="2026-12-08 15:30", participant_emails=["sam.wilson@example.com"])

    assert call("cancel_meeting", meeting_id=1).startswith("Cancelled")
    assert read("SELECT * FROM meetings") == []
    assert read("SELECT * FROM meeting_participants") == []


@pytest.mark.parametrize("tool_name, arguments", [
    ("update_meeting", {"meeting_id": 99, "title": "x", "start_at": "2026-12-08 15:00",
                        "end_at": "2026-12-08 15:30", "participant_emails": []}),
    ("cancel_meeting", {"meeting_id": 99}),
])
def test_changing_a_meeting_that_does_not_exist_is_an_error(tool_name, arguments):
    assert call(tool_name, **arguments).startswith("ERROR")


# ---------------- Bad requests from the model ----------------


def test_an_unknown_tool_or_bad_arguments_become_an_error_not_a_crash():
    assert tools.run_tool("delete_everything", "{}").startswith("ERROR")
    assert tools.run_tool("create_meeting", '{"title": "x"}').startswith("ERROR")  # missing arguments
    assert tools.run_tool("run_sql_query", "this is not JSON").startswith("ERROR")


def test_every_tool_on_the_menu_exists():
    assert [item["function"]["name"] for item in tools.TOOL_MENU] == list(tools.TOOLS)


# ---------------- The prompt ----------------


def test_the_model_is_shown_today_the_user_and_the_database_tables():
    prompt = agent.system_prompt()

    assert "Monday 2026-12-07 (today)" in prompt
    assert "Tuesday 2026-12-08 (tomorrow)" in prompt
    assert "Sunday 2026-12-20" in prompt  # the 14th day
    assert tools.CURRENT_USER_EMAIL in prompt
    assert "CREATE TABLE IF NOT EXISTS meeting_participants" in prompt  # the metadata


# ---------------- The agent loop, with a pretend model ----------------


def pretend_response(text="", tool_name=None, arguments=None):
    """Build a reply that looks exactly like one from a real model, with 100 + 20 tokens."""
    message = {"role": "assistant", "content": text}
    if tool_name:
        message["tool_calls"] = [{
            "id": "call_1", "type": "function",
            "function": {"name": tool_name, "arguments": json.dumps(arguments)},
        }]
    return ChatCompletion.model_validate({
        "id": "test", "object": "chat.completion", "created": 0, "model": "pretend",
        "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    })


def test_the_loop_runs_the_tools_shows_the_results_and_counts_tokens(monkeypatch):
    """The pretend model reads (a query), then writes (create_meeting), then answers.

    This proves the loop works without spending a single real model call.
    """
    seen_by_model = []

    def pretend_model(messages):
        seen_by_model.append(messages[-1])
        if len(seen_by_model) == 1:
            return pretend_response(tool_name="run_sql_query", arguments={
                "sql": "SELECT email FROM users WHERE full_name LIKE '%Sam%'"})
        if len(seen_by_model) == 2:
            return pretend_response(tool_name="create_meeting", arguments={
                "title": "Call with Sam", "start_at": "2026-12-08 15:00", "end_at": "2026-12-08 15:30",
                "participant_emails": ["sam.wilson@example.com"]})
        return pretend_response(text="Done! Your call with Sam is booked.")

    monkeypatch.setattr(agent, "ask_model", pretend_model)

    result = agent.run_agent("Book a 30-min call with Sam tomorrow at 3pm", [])

    assert result["answer"] == "Done! Your call with Sam is booked."
    assert [c["tool"] for c in result["tool_calls"]] == ["run_sql_query", "create_meeting"]
    assert result["input_tokens"] == 300 and result["output_tokens"] == 60  # 3 model calls
    assert "sam.wilson@example.com" in seen_by_model[1]["content"]  # the model saw the query's rows
    assert seen_by_model[2]["content"].startswith("Created")  # ...and then the write's result
    assert len(read("SELECT * FROM meetings")) == 1


# ---------------- The SQL script: create_db.sql ----------------


def test_create_db_sql_makes_the_same_database_as_tools_py(tmp_path):
    """create_db.sql and tools.py must create exactly the same tables and the same users."""
    script = (Path(__file__).resolve().parent.parent / "db" / "create_db.sql").read_text(encoding="utf-8")
    from_script = sqlite3.connect(tmp_path / "from_script.db")
    from_script.executescript(script)

    tables = "SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name"
    users = "SELECT email, full_name FROM users ORDER BY email"
    with tools.open_database(read_only=True) as from_python:
        assert from_script.execute(tables).fetchall() == [tuple(row) for row in from_python.execute(tables)]
        assert from_script.execute(users).fetchall() == [tuple(row) for row in from_python.execute(users)]
    from_script.close()
