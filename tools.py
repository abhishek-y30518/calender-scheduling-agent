"""tools.py - the agent's hands: the only things it can actually DO.

Three parts:

  1. The calendar file  - read and save events in calendar.json
  2. The three tools    - create_event, list_events, cancel_event (every rule lives here)
  3. The tool menu      - what the model is told about each tool, and run_tool

There is no AI in this file. It is plain Python, so every rule always works the same way,
and it can be tested for free (see test_tools.py).
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

CALENDAR_FILE = Path(os.getenv("CALENDAR_FILE", "calendar.json"))
TIME_FORMAT = "%Y-%m-%d %H:%M"  # how a time is written, e.g. "2026-12-08 15:00"


# =====================================================================
# 1. The calendar file
# =====================================================================
#
# calendar.json is a list with one entry per event:
#   [{"title": "Call with Sam", "start": "2026-12-08 15:00", "end": "2026-12-08 15:30"}]


def now() -> datetime:
    """The time right now, to the minute. Tests and evals replace this with a fixed time."""
    return datetime.now().replace(second=0, microsecond=0)


def load_events() -> list[dict]:
    """Read every event from the file. No file yet means an empty calendar."""
    if not CALENDAR_FILE.exists():
        return []
    return json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))


def save_events(events: list[dict]) -> None:
    """Save every event to the file, in time order.

    We write a temporary file first and then swap it in, so a crash half way through can
    never leave a half-written calendar behind.
    """
    events = sorted(events, key=lambda event: event["start"])
    temporary_file = CALENDAR_FILE.with_suffix(".tmp")
    temporary_file.write_text(json.dumps(events, indent=2), encoding="utf-8")
    temporary_file.replace(CALENDAR_FILE)


def start_of(event: dict) -> datetime:
    return datetime.strptime(event["start"], TIME_FORMAT)


def end_of(event: dict) -> datetime:
    return datetime.strptime(event["end"], TIME_FORMAT)


def describe(event: dict) -> str:
    """One readable line, e.g.  "Call with Sam" on Tue 08 Dec 2026, 15:00-15:30"""
    return f'"{event["title"]}" on {start_of(event):%a %d %b %Y, %H:%M}-{end_of(event):%H:%M}'


def upcoming_events() -> list[dict]:
    """Events that have not finished yet, soonest first."""
    return [event for event in load_events() if end_of(event) > now()]


# =====================================================================
# 2. The three tools
# =====================================================================
#
# The model fills in dates as "2026-12-08" and times as "15:00". It never has to work a date
# out: the system prompt (agent.py) shows it a 14-day calendar to look dates up in.
#
# Every tool returns one piece of text: what happened, or a line starting with ERROR or
# CONFLICT, which always means nothing was changed. A tool never crashes.


def create_event(title: str, day: str, start_time: str, duration_minutes: int) -> str:
    """Save one new event, if every rule allows it."""
    try:
        start = datetime.strptime(f"{day} {start_time}", TIME_FORMAT)
        minutes = int(duration_minutes)
    except ValueError:
        return "ERROR: the day must look like 2026-12-08 and the time like 15:00. Nothing was saved."

    if not title.strip():
        return "ERROR: the event needs a title. Nothing was saved."
    if not 1 <= minutes <= 24 * 60:
        return "ERROR: an event must last between 1 minute and 24 hours. Nothing was saved."
    if start < now():
        return f"ERROR: {start:%a %d %b %Y, %H:%M} is in the past. Nothing was saved."

    end = start + timedelta(minutes=minutes)
    events = load_events()

    # Two events overlap when each one starts before the other one ends.
    for event in events:
        if start < end_of(event) and start_of(event) < end:
            return f"CONFLICT: that time overlaps {describe(event)}. Nothing was saved."

    new_event = {"title": title.strip(), "start": start.strftime(TIME_FORMAT), "end": end.strftime(TIME_FORMAT)}
    save_events(events + [new_event])
    return f"Saved {describe(new_event)}."


def list_events(day: str) -> str:
    """List the events that start on one day."""
    try:
        wanted_day = datetime.strptime(day, "%Y-%m-%d").date()
    except ValueError:
        return "ERROR: the day must look like 2026-12-08."

    found = [event for event in load_events() if start_of(event).date() == wanted_day]
    if not found:
        return f"No events on {wanted_day:%a %d %b %Y}."
    return f"Events on {wanted_day:%a %d %b %Y}:\n" + "\n".join("- " + describe(e) for e in found)


def cancel_event(title: str, day: str = "") -> str:
    """Cancel one upcoming event, but only if exactly one event matches."""
    # Every word the user gave must be in the event's title ("the" and "a" don't count).
    words = [word for word in title.lower().split() if word not in {"the", "a", "an", "my"}]
    matches = [
        event for event in upcoming_events()
        if all(word in event["title"].lower() for word in words)
        and (not day or event["start"].startswith(day))  # the day, if the user said one
    ]

    if not matches:
        return "ERROR: no upcoming event matches that. Nothing was cancelled."
    if len(matches) > 1:
        # The rule: never guess. List them all, cancel none, and let the user choose.
        lines = "\n".join("- " + describe(event) for event in matches)
        return f"ERROR: {len(matches)} events match, so nothing was cancelled. Ask the user which one:\n{lines}"

    events = load_events()
    events.remove(matches[0])
    save_events(events)
    return f"Cancelled {describe(matches[0])}."


# =====================================================================
# 3. The tool menu: what the model is told about each tool
# =====================================================================
#
# The model never sees our Python code. It only sees this "menu": each tool's name, what
# it is for, and what to fill in. This is the standard format OpenAI-style APIs use.

DAY = {"type": "string", "description": 'A date like "2026-12-08". Look it up in the 14-day calendar.'}

TOOL_MENU = [
    {
        "type": "function",
        "function": {
            "name": "create_event",
            "description": "Save one new event in the calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": 'A short name, e.g. "Call with Sam".'},
                    "day": DAY,
                    "start_time": {"type": "string", "description": 'The start time, 24-hour, e.g. "15:00".'},
                    "duration_minutes": {"type": "integer", "description": "How long it lasts, in minutes."},
                },
                "required": ["title", "day", "start_time", "duration_minutes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_events",
            "description": "List the events on one day.",
            "parameters": {"type": "object", "properties": {"day": DAY}, "required": ["day"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_event",
            "description": "Cancel one upcoming event. If several match, nothing is cancelled and they are all listed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": 'Words from the event\'s title, e.g. "call with Sam".'},
                    "day": {"type": "string", "description": 'Only if the user said the day: a date like "2026-12-08".'},
                },
                "required": ["title"],
            },
        },
    },
]

# The name the model uses -> the Python function that does the work.
TOOLS = {"create_event": create_event, "list_events": list_events, "cancel_event": cancel_event}


def run_tool(name: str, arguments_json: str) -> str:
    """Run the tool the model asked for. A bad request becomes an ERROR line, not a crash.

    The model sends its arguments as JSON text, e.g. '{"day": "2026-12-11"}'.
    """
    if name not in TOOLS:
        return f"ERROR: there is no tool called '{name}'."
    try:
        return TOOLS[name](**json.loads(arguments_json or "{}"))
    except (json.JSONDecodeError, TypeError, AttributeError):  # broken JSON, or wrong arguments
        return f"ERROR: the arguments for {name} were wrong. Check the tool's description."
