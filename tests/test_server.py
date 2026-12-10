"""test_server.py - tests for the FastAPI web server. No real model is used: free and instant.

Run them with:  pytest

Every test gets a fresh database, an empty chat_history folder in a temporary place, a frozen
clock (Monday 7 December 2026, 09:00), and a fake agent that answers without the internet.
"""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from calendar_agent import agent, tools
from calendar_agent.web import server

MONDAY_9AM = datetime(2026, 12, 7, 9, 0)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "DB_FILE", tmp_path / "calendar.db")
    monkeypatch.setattr(tools, "now", lambda: MONDAY_9AM)
    monkeypatch.setattr(server, "HISTORY_FOLDER", tmp_path / "chat_history")
    with TestClient(server.app) as test_client:  # "with" runs the startup: the database is made
        yield test_client


def fake_agent(answer="Done.", tool_calls=(), tokens=(100, 20)):
    """A stand-in for agent.run_agent that records what it was given."""
    seen = []

    def run_agent(user_message, history):
        seen.append({"user_message": user_message, "history": history})
        return {
            "answer": answer,
            "tool_calls": list(tool_calls),
            "input_tokens": tokens[0],
            "output_tokens": tokens[1],
        }

    run_agent.seen = seen
    return run_agent


# ---------------- The page ----------------


def test_the_home_page_and_its_files_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Calendar Agent" in page.text
    for file in ("/static/app.js", "/static/style.css"):
        assert client.get(file).status_code == 200


# ---------------- Info and meetings ----------------


def test_info_gives_today_the_user_and_the_registered_people(client):
    info = client.get("/api/info").json()
    assert info["now"] == "2026-12-07 09:00"
    assert info["user_email"] == tools.CURRENT_USER_EMAIL
    assert info["model"] == agent.MODEL
    assert len(info["users"]) == len(tools.USERS)


def test_meetings_shows_upcoming_ones_with_names(client):
    tools.create_meeting("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30", ["sam.wilson@example.com"])
    tools.create_meeting("Old one", "2026-12-01 10:00", "2026-12-01 11:00", [])  # already over

    meetings = client.get("/api/meetings").json()
    assert [m["title"] for m in meetings] == ["Call with Sam"]
    assert meetings[0]["organizer_name"] == "John Doe"
    assert meetings[0]["participants"] == [{"email": "sam.wilson@example.com", "full_name": "Sam Wilson"}]


# ---------------- Chats ----------------


def test_a_new_chat_is_empty_and_has_no_file_until_the_first_message(client):
    chat = client.post("/api/chats").json()
    assert chat["messages"] == [] and chat["total_tokens"] == 0
    assert client.get("/api/chats").json() == []
    assert client.get(f"/api/chats/{chat['chat_id']}").status_code == 404


def test_sending_a_message_saves_the_question_and_the_answer(client, monkeypatch):
    calls = [{"tool": "create_meeting", "arguments": "{}", "result": "Created meeting #1: ..."}]
    run = fake_agent("Booked: Call with Sam.", calls)
    monkeypatch.setattr(agent, "run_agent", run)
    chat_id = client.post("/api/chats").json()["chat_id"]

    reply = client.post(f"/api/chats/{chat_id}/messages", json={"message": "  Book a call with Sam  "})
    assert reply.status_code == 200
    body = reply.json()
    assert body["message"]["content"] == "Booked: Call with Sam."
    assert body["message"]["tool_calls"] == calls
    assert body["total_tokens"] == 120
    assert run.seen[0]["user_message"] == "Book a call with Sam"  # spaces trimmed

    saved = json.loads((server.HISTORY_FOLDER / f"{chat_id}.json").read_text(encoding="utf-8"))
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["total_tokens"] == 120
    assert client.get("/api/chats").json()[0]["title"] == "Book a call with Sam"


def test_the_agent_sees_the_earlier_words_of_the_chat(client, monkeypatch):
    run = fake_agent("OK.")
    monkeypatch.setattr(agent, "run_agent", run)
    chat_id = client.post("/api/chats").json()["chat_id"]

    client.post(f"/api/chats/{chat_id}/messages", json={"message": "first"})
    client.post(f"/api/chats/{chat_id}/messages", json={"message": "second"})

    assert run.seen[1]["history"] == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "OK."},
    ]
    assert client.get(f"/api/chats/{chat_id}").json()["total_tokens"] == 240


def test_a_model_failure_is_a_clear_error_and_the_question_is_kept(client, monkeypatch):
    def broken(user_message, history):
        raise RuntimeError("no internet")

    monkeypatch.setattr(agent, "run_agent", broken)
    chat_id = client.post("/api/chats").json()["chat_id"]

    reply = client.post(f"/api/chats/{chat_id}/messages", json={"message": "hello"})
    assert reply.status_code == 502
    assert "nothing was changed" in reply.json()["detail"]
    assert [m["role"] for m in client.get(f"/api/chats/{chat_id}").json()["messages"]] == ["user"]


@pytest.mark.parametrize("message", ["", "   ", "x" * (server.MAX_MESSAGE + 1)])
def test_empty_or_too_long_messages_are_refused(client, monkeypatch, message):
    run = fake_agent()
    monkeypatch.setattr(agent, "run_agent", run)
    chat_id = client.post("/api/chats").json()["chat_id"]
    assert client.post(f"/api/chats/{chat_id}/messages", json={"message": message}).status_code == 422
    assert run.seen == []


def test_deleting_a_chat_removes_its_file_but_not_its_meetings(client, monkeypatch):
    monkeypatch.setattr(agent, "run_agent", fake_agent())
    tools.create_meeting("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30", [])
    chat_id = client.post("/api/chats").json()["chat_id"]
    client.post(f"/api/chats/{chat_id}/messages", json={"message": "hi"})

    assert client.delete(f"/api/chats/{chat_id}").status_code == 200
    assert client.get("/api/chats").json() == []
    assert len(client.get("/api/meetings").json()) == 1


@pytest.mark.parametrize("bad_id", ["..%2F..%2Fsecret", "not-a-chat", "2026-12-08_17-51-48.json"])
def test_a_chat_id_can_never_point_outside_the_history_folder(client, bad_id):
    assert client.get(f"/api/chats/{bad_id}").status_code == 404
    assert client.delete(f"/api/chats/{bad_id}").status_code == 404
    assert client.post(f"/api/chats/{bad_id}/messages", json={"message": "hi"}).status_code == 404
