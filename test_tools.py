"""test_tools.py - tests for our own code. No real model is used, so they are free and instant.

Run them with:  pytest

Tests check the code (the rules always work). Evals (evals.py) check the AI (the model
picks the right tool with the right details). Both are needed.

Every test gets an empty calendar file in a temporary folder, and a frozen clock:
it is always Monday 7 December 2026, 09:00, so tomorrow is always Tuesday 2026-12-08.
"""

import json
from datetime import datetime

import pytest
from openai.types.chat import ChatCompletion

import agent
import tools

MONDAY_9AM = datetime(2026, 12, 7, 9, 0)


@pytest.fixture(autouse=True)
def empty_calendar_and_frozen_clock(tmp_path, monkeypatch):
    """Runs before every test: a fresh calendar file, and a clock stuck at Monday 09:00."""
    monkeypatch.setattr(tools, "CALENDAR_FILE", tmp_path / "calendar.json")
    monkeypatch.setattr(tools, "now", lambda: MONDAY_9AM)


def add(title, start, end):
    """Put an event straight into the calendar file, skipping the rules."""
    tools.save_events(tools.load_events() + [{"title": title, "start": start, "end": end}])


# ---------------- Acceptance criterion 1: book with the right date and time ----------------


def test_create_saves_the_right_date_and_time():
    result = tools.create_event("Call with Sam", "2026-12-08", "15:00", 30)

    assert result.startswith("Saved")
    assert tools.load_events() == [
        {"title": "Call with Sam", "start": "2026-12-08 15:00", "end": "2026-12-08 15:30"}
    ]


@pytest.mark.parametrize("day, start_time", [("tomorrow", "15:00"), ("2026-12-08", "3pm"), ("2026-13-45", "15:00")])
def test_create_refuses_a_badly_written_day_or_time(day, start_time):
    result = tools.create_event("Call with Sam", day, start_time, 30)

    assert result.startswith("ERROR")
    assert tools.load_events() == []


def test_the_model_is_shown_today_and_a_14_day_calendar():
    prompt = agent.system_prompt()

    assert "Monday 2026-12-07 (today)" in prompt
    assert "Tuesday 2026-12-08 (tomorrow)" in prompt
    assert "Monday 2026-12-14" in prompt  # so "next Monday" can be looked up
    assert "Sunday 2026-12-20" in prompt  # the 14th day


# ---------------- Acceptance criterion 2: list only that day ----------------


def test_list_shows_only_that_day():
    add("Dentist", "2026-12-10 10:00", "2026-12-10 10:30")  # Thursday
    add("Team lunch", "2026-12-11 13:00", "2026-12-11 14:00")  # Friday
    add("Yoga", "2026-12-12 09:00", "2026-12-12 10:00")  # Saturday

    result = tools.list_events("2026-12-11")

    assert "Team lunch" in result
    assert "Dentist" not in result
    assert "Yoga" not in result


def test_list_an_empty_day():
    assert tools.list_events("2026-12-08").startswith("No events")


# ---------------- Acceptance criterion 3: overlaps are refused ----------------


def test_overlap_is_refused_names_the_event_and_saves_nothing():
    add("Design review", "2026-12-08 15:00", "2026-12-08 16:00")

    result = tools.create_event("Call with Sam", "2026-12-08", "15:30", 30)

    assert result.startswith("CONFLICT")
    assert "Design review" in result
    assert len(tools.load_events()) == 1


def test_back_to_back_events_are_fine():
    add("Design review", "2026-12-08 15:00", "2026-12-08 16:00")

    result = tools.create_event("Call with Sam", "2026-12-08", "16:00", 30)  # starts as the other ends

    assert result.startswith("Saved")
    assert len(tools.load_events()) == 2


# ---------------- Acceptance criterion 4: cancel, but never guess ----------------


def test_cancel_removes_the_matching_event():
    add("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30")

    result = tools.cancel_event("the call with Sam")

    assert result.startswith("Cancelled")
    assert tools.load_events() == []


def test_cancel_with_two_matches_lists_both_and_cancels_neither():
    add("Call with Sam about budget", "2026-12-08 15:00", "2026-12-08 15:30")
    add("Call with Sam about hiring", "2026-12-10 11:00", "2026-12-10 11:30")

    result = tools.cancel_event("call with Sam")

    assert result.startswith("ERROR")
    assert "budget" in result and "hiring" in result
    assert len(tools.load_events()) == 2


def test_cancel_can_be_narrowed_down_by_day():
    add("Call with Sam about budget", "2026-12-08 15:00", "2026-12-08 15:30")
    add("Call with Sam about hiring", "2026-12-10 11:00", "2026-12-10 11:30")

    result = tools.cancel_event("call with Sam", day="2026-12-10")

    assert "hiring" in result
    assert [e["title"] for e in tools.load_events()] == ["Call with Sam about budget"]


def test_cancel_with_no_match_changes_nothing():
    add("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30")

    assert tools.cancel_event("dentist").startswith("ERROR")
    assert len(tools.load_events()) == 1


# ---------------- Acceptance criterion 5: no bookings in the past ----------------


@pytest.mark.parametrize("day, start_time", [("2026-12-06", "15:00"), ("2026-12-07", "08:00")])  # yesterday, earlier today
def test_booking_in_the_past_is_refused(day, start_time):
    result = tools.create_event("Call with Sam", day, start_time, 30)

    assert result.startswith("ERROR")
    assert "past" in result
    assert tools.load_events() == []


# ---------------- Bad requests from the model ----------------


def test_an_unknown_tool_or_bad_arguments_become_an_error_not_a_crash():
    assert tools.run_tool("delete_everything", "{}").startswith("ERROR")
    assert tools.run_tool("create_event", '{"title": "x"}').startswith("ERROR")  # missing arguments
    assert tools.run_tool("list_events", "this is not JSON").startswith("ERROR")


def test_every_tool_on_the_menu_exists():
    assert [item["function"]["name"] for item in tools.TOOL_MENU] == list(tools.TOOLS)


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


def test_the_loop_runs_the_tool_shows_the_result_and_counts_tokens(monkeypatch):
    """First the pretend model asks for create_event, then it answers with text.

    This proves the loop works without spending a single real model call.
    """
    seen_by_model = []

    def pretend_model(messages):
        seen_by_model.append(messages[-1])
        if messages[-1]["role"] == "user":
            return pretend_response(tool_name="create_event", arguments={
                "title": "Call with Sam", "day": "2026-12-08", "start_time": "15:00", "duration_minutes": 30,
            })
        return pretend_response(text="Done! Your call with Sam is booked.")

    monkeypatch.setattr(agent, "ask_model", pretend_model)

    result = agent.run_agent("Book a 30-min call with Sam tomorrow at 3pm", [])

    assert result["answer"] == "Done! Your call with Sam is booked."
    assert result["tools_used"] == ["create_event"]
    assert result["input_tokens"] == 200 and result["output_tokens"] == 40  # 2 model calls
    assert seen_by_model[1]["role"] == "tool"  # the second time, the model saw the tool's result
    assert seen_by_model[1]["content"].startswith("Saved")
    assert len(tools.load_events()) == 1
