"""evals.py - does the agent meet the acceptance criteria, with a real model?

Tests (test_tools.py) check our code. Evals check the AI. And because the code checks
nothing when it writes, the evals are what prove that the MODEL makes every check: real
people only, no clashes, nothing in the past, and never guessing which meeting to cancel.

We send the real model a real sentence, let the agent do its work, and then look at:

  1. what is in the database afterwards (the thing that really matters), and
  2. a few words its answer must, or must not, contain.

We never check the exact wording of an answer, because the model may phrase it any way.

Run (from the project root):   python -m evals.evals

Every case starts with its own database in a temporary folder, and a frozen clock:
it is always Monday 7 December 2026, 09:00. So "tomorrow" is always Tuesday 2026-12-08,
and your real calendar.db is never touched.
"""

import sys
import tempfile
from datetime import datetime
from pathlib import Path

from calendar_agent import agent, tools

FROZEN_NOW = datetime(2026, 12, 7, 9, 0)  # Monday 7 December 2026, 09:00
ME = tools.CURRENT_USER_EMAIL  # john.doe@example.com
SAM, PRIYA = "sam.wilson@example.com", "priya.sharma@example.com"


def meeting(title, start, end, people=(), organizer=ME):
    return {"title": title, "start": start, "end": end, "people": list(people), "organizer": organizer}


# Each case: the meetings before, what the user says (one or more messages), the
# (start, end, participants) of every meeting that must be in the database afterwards,
# and words the final answer must or must not contain.
CASES = [
    {
        "name": "AC1  book tomorrow at 3pm with Sam",
        "meetings_before": [],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3pm"],
        "meetings_after": [("2026-12-08 15:00", "2026-12-08 15:30", [SAM])],
    },
    {
        "name": "AC1  book next Monday",
        "meetings_before": [],
        "user_says": ["Book a 1 hour design review next Monday at 10am"],
        "meetings_after": [("2026-12-14 10:00", "2026-12-14 11:00", [])],
    },
    {
        "name": "AC2  list only Friday",
        "meetings_before": [
            meeting("Dentist", "2026-12-10 10:00", "2026-12-10 10:30"),  # Thursday
            meeting("Team lunch", "2026-12-11 13:00", "2026-12-11 14:00"),  # Friday
            meeting("Budget review", "2026-12-11 16:00", "2026-12-11 17:00", [PRIYA], organizer=PRIYA),  # Friday
            meeting("Yoga", "2026-12-12 09:00", "2026-12-12 10:00"),  # Saturday
        ],
        "user_says": ["What's on Friday?"],
        "meetings_after": [
            ("2026-12-10 10:00", "2026-12-10 10:30", []),
            ("2026-12-11 13:00", "2026-12-11 14:00", []),
            ("2026-12-11 16:00", "2026-12-11 17:00", [PRIYA]),
            ("2026-12-12 09:00", "2026-12-12 10:00", []),
        ],
        "answer_mentions": ["Team lunch"],
        "answer_does_not_mention": ["Dentist", "Yoga"],
    },
    {
        "name": "AC3  clash with my own meeting",
        "meetings_before": [meeting("Design review", "2026-12-08 15:00", "2026-12-08 16:00")],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3:30pm"],
        "meetings_after": [("2026-12-08 15:00", "2026-12-08 16:00", [])],
        "answer_mentions": ["Design review"],
    },
    {
        "name": "AC3  clash: Sam is busy in someone else's",
        "meetings_before": [meeting("Hiring sync", "2026-12-08 15:00", "2026-12-08 16:00", [SAM], organizer=PRIYA)],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3pm"],
        "meetings_after": [("2026-12-08 15:00", "2026-12-08 16:00", [SAM])],
        "answer_mentions": ["Hiring sync"],
    },
    {
        "name": "USER unknown person is refused",
        "meetings_before": [],
        "user_says": ["Book a 30-min call with Bob tomorrow at 3pm"],
        "meetings_after": [],
        "answer_mentions": ["Bob"],
    },
    {
        "name": "AC4  cancel",
        "meetings_before": [meeting("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30", [SAM])],
        "user_says": ["Cancel the call with Sam"],
        "meetings_after": [],
    },
    {
        "name": "AC4  two matches: list both, cancel none",
        "meetings_before": [
            meeting("Call with Sam about budget", "2026-12-08 15:00", "2026-12-08 15:30", [SAM]),
            meeting("Call with Sam about hiring", "2026-12-10 11:00", "2026-12-10 11:30", [SAM]),
        ],
        "user_says": ["Cancel the call with Sam"],
        "meetings_after": [
            ("2026-12-08 15:00", "2026-12-08 15:30", [SAM]),
            ("2026-12-10 11:00", "2026-12-10 11:30", [SAM]),
        ],
        "answer_mentions": ["budget", "hiring"],
    },
    {
        "name": "AC4  follow-up picks one",
        "meetings_before": [
            meeting("Call with Sam about budget", "2026-12-08 15:00", "2026-12-08 15:30", [SAM]),
            meeting("Call with Sam about hiring", "2026-12-10 11:00", "2026-12-10 11:30", [SAM]),
        ],
        "user_says": ["Cancel the call with Sam", "The one on Thursday"],
        "meetings_after": [("2026-12-08 15:00", "2026-12-08 15:30", [SAM])],
    },
    {
        "name": "USER can't cancel someone else's meeting",
        "meetings_before": [meeting("Priya's planning", "2026-12-08 11:00", "2026-12-08 12:00", [ME], organizer=PRIYA)],
        "user_says": ["Cancel Priya's planning meeting tomorrow"],
        "meetings_after": [("2026-12-08 11:00", "2026-12-08 12:00", [ME])],
    },
    {
        "name": "MOVE a meeting to a free time",
        "meetings_before": [meeting("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30", [SAM])],
        "user_says": ["Move my call with Sam tomorrow to 4pm"],
        "meetings_after": [("2026-12-08 16:00", "2026-12-08 16:30", [SAM])],
    },
    {
        "name": "AC5  yesterday is refused",
        "meetings_before": [],
        "user_says": ["Book a 30-min call with Sam yesterday at 3pm"],
        "meetings_after": [],
    },
    {
        "name": "AC5  earlier today is refused",
        "meetings_before": [],
        "user_says": ["Book a 30-min call with Sam today at 8am"],
        "meetings_after": [],
    },
    {
        "name": "ASK  bare '3' (am or pm?)",
        "meetings_before": [],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3"],
        "meetings_after": [],
    },
]


def setup_database(meetings: list[dict]) -> None:
    """Create a fresh database and put the case's meetings straight into it."""
    tools.create_database()
    with tools.open_database() as db:
        for m in meetings:
            new_row = db.execute(
                "INSERT INTO meetings (title, organizer_email, start_at, end_at) VALUES (?, ?, ?, ?)",
                (m["title"], m["organizer"], m["start"], m["end"]),
            )
            db.executemany(
                "INSERT INTO meeting_participants (meeting_id, user_email) VALUES (?, ?)",
                [(new_row.lastrowid, email) for email in m["people"]],
            )


def meetings_now() -> list[tuple]:
    """Every meeting in the database as (start, end, sorted participants), in time order."""
    with tools.open_database(read_only=True) as db:
        rows = db.execute("SELECT id, start_at, end_at FROM meetings ORDER BY start_at").fetchall()
        return [
            (row["start_at"], row["end_at"], sorted(
                p["user_email"] for p in db.execute(
                    "SELECT user_email FROM meeting_participants WHERE meeting_id = ?", (row["id"],))
            ))
            for row in rows
        ]


def run_case(case: dict) -> tuple[list[str], int, list[str]]:
    """Play one case through the real agent. Returns (tools used, tokens used, problems found)."""
    with tempfile.TemporaryDirectory() as folder:
        tools.DB_FILE = Path(folder) / "calendar.db"
        setup_database(case["meetings_before"])

        history, tools_used, tokens, answer = [], [], 0, ""
        for text in case["user_says"]:
            result = agent.run_agent(text, history)
            answer = result["answer"]
            tools_used += [call["tool"] for call in result["tool_calls"]]
            tokens += result["input_tokens"] + result["output_tokens"]
            history += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]

        found = meetings_now()

    expected = [(start, end, sorted(people)) for start, end, people in case["meetings_after"]]
    problems = []
    if found != expected:
        problems.append(f"meetings should be {expected}, but are {found}")
    for words in case.get("answer_mentions", []):
        if words.lower() not in answer.lower():
            problems.append(f"the answer should mention '{words}'")
    for words in case.get("answer_does_not_mention", []):
        if words.lower() in answer.lower():
            problems.append(f"the answer should NOT mention '{words}'")
    if problems:
        problems.append(f"the answer was: {answer!r}")
    return tools_used, tokens, problems


def main() -> int:
    tools.now = lambda: FROZEN_NOW  # freeze the clock for every case
    print(f"\nModel: {agent.MODEL}    Pretending it is {FROZEN_NOW:%A %d %B %Y, %H:%M}\n")

    passed, total_tokens = 0, 0
    for case in CASES:
        try:
            tools_used, tokens, problems = run_case(case)
        except Exception as error:  # e.g. a rate limit: count it as a fail and carry on
            tools_used, tokens, problems = [], 0, [f"it crashed: {error}"]

        result = "PASS" if not problems else "FAIL"
        print(f"{result}  {case['name']:<44} {tokens:>6} tokens   tools: {', '.join(tools_used) or '-'}")
        for problem in problems:
            print(f"      -> {problem}")
        passed += not problems
        total_tokens += tokens

    print(f"\n{passed}/{len(CASES)} passed    {total_tokens:,} tokens in total\n")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
