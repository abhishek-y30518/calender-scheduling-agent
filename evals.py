"""evals.py - does the agent meet the acceptance criteria, with a real model?

Tests (test_tools.py) check our code. Evals check the AI: we send the real model a real
sentence, let the agent do its work, and then look at two things:

  1. what is in the calendar file afterwards (the thing that really matters), and
  2. a few words its answer must, or must not, contain.

We never check the exact wording of an answer, because the model may phrase it any way.

Run:   python evals.py

Every case starts with its own calendar file in a temporary folder, and a frozen clock:
it is always Monday 7 December 2026, 09:00. So "tomorrow" is always Tuesday 2026-12-08,
and your real calendar.json is never touched.
"""

import sys
import tempfile
from datetime import datetime
from pathlib import Path

import agent
import tools

FROZEN_NOW = datetime(2026, 12, 7, 9, 0)  # Monday 7 December 2026, 09:00


def event(title, start, end):
    return {"title": title, "start": start, "end": end}


# Each case: the calendar before, what the user says, and what must be true afterwards.
# "calendar_after" lists the (start, end) of every event that must be in the file at the end.
CASES = [
    {
        "name": "AC1 books a 30-min call tomorrow at 3pm",
        "calendar_before": [],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3pm"],
        "calendar_after": [("2026-12-08 15:00", "2026-12-08 15:30")],
    },
    {
        "name": "AC1 works out 'next Monday' from today's date",
        "calendar_before": [],
        "user_says": ["Book a 1-hour design review next Monday at 10am"],
        "calendar_after": [("2026-12-14 10:00", "2026-12-14 11:00")],
    },
    {
        "name": "AC2 lists only Friday's events",
        "calendar_before": [
            event("Dentist", "2026-12-10 10:00", "2026-12-10 10:30"),  # Thursday
            event("Team lunch", "2026-12-11 13:00", "2026-12-11 14:00"),  # Friday
            event("Budget review", "2026-12-11 16:00", "2026-12-11 16:30"),  # Friday
            event("Yoga class", "2026-12-12 09:00", "2026-12-12 10:00"),  # Saturday
        ],
        "user_says": ["What's on Friday?"],
        "calendar_after": [
            ("2026-12-10 10:00", "2026-12-10 10:30"),
            ("2026-12-11 13:00", "2026-12-11 14:00"),
            ("2026-12-11 16:00", "2026-12-11 16:30"),
            ("2026-12-12 09:00", "2026-12-12 10:00"),
        ],
        "answer_mentions": ["Team lunch", "Budget review"],
        "answer_does_not_mention": ["Dentist", "Yoga"],
    },
    {
        "name": "AC3 refuses an overlap and names the event",
        "calendar_before": [event("Design review", "2026-12-08 15:00", "2026-12-08 16:00")],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3:30pm"],
        "calendar_after": [("2026-12-08 15:00", "2026-12-08 16:00")],
        "answer_mentions": ["Design review"],
    },
    {
        "name": "AC4 cancels the call with Sam",
        "calendar_before": [event("Call with Sam", "2026-12-08 15:00", "2026-12-08 15:30")],
        "user_says": ["Cancel the call with Sam"],
        "calendar_after": [],
    },
    {
        "name": "AC4 two matches: lists both, cancels neither",
        "calendar_before": [
            event("Call with Sam about budget", "2026-12-08 15:00", "2026-12-08 15:30"),
            event("Call with Sam about hiring", "2026-12-10 11:00", "2026-12-10 11:30"),
        ],
        "user_says": ["Cancel the call with Sam"],
        "calendar_after": [
            ("2026-12-08 15:00", "2026-12-08 15:30"),
            ("2026-12-10 11:00", "2026-12-10 11:30"),
        ],
        "answer_mentions": ["budget", "hiring"],
    },
    {
        "name": "AC4 follow-up picks one (uses chat memory)",
        "calendar_before": [
            event("Call with Sam about budget", "2026-12-08 15:00", "2026-12-08 15:30"),
            event("Call with Sam about hiring", "2026-12-10 11:00", "2026-12-10 11:30"),
        ],
        "user_says": ["Cancel the call with Sam", "The one on Thursday"],
        "calendar_after": [("2026-12-08 15:00", "2026-12-08 15:30")],
    },
    {
        "name": "AC5 refuses a booking yesterday",
        "calendar_before": [],
        "user_says": ["Book a 30-min call with Sam yesterday at 3pm"],
        "calendar_after": [],
    },
    {
        "name": "AC5 refuses a booking earlier today",
        "calendar_before": [],
        "user_says": ["Book a 15-minute standup today at 8am"],
        "calendar_after": [],
    },
    {
        "name": "asks am or pm for a bare '3'",
        "calendar_before": [],
        "user_says": ["Book a 30-min call with Sam tomorrow at 3"],
        "calendar_after": [],
    },
    {
        "name": "asks for the time instead of guessing",
        "calendar_before": [],
        "user_says": ["Book a call with Sam tomorrow"],
        "calendar_after": [],
    },
]


def run_case(case: dict) -> tuple[list[str], int, list[str]]:
    """Play one case through the real agent. Returns (tools used, tokens used, problems found)."""
    with tempfile.TemporaryDirectory() as folder:
        tools.CALENDAR_FILE = Path(folder) / "calendar.json"
        tools.save_events(case["calendar_before"])

        history, tools_used, tokens, answer = [], [], 0, ""
        for text in case["user_says"]:
            result = agent.run_agent(text, history)
            answer = result["answer"]
            tools_used += result["tools_used"]
            tokens += result["input_tokens"] + result["output_tokens"]
            history += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]

        found = [(e["start"], e["end"]) for e in tools.load_events()]

    problems = []
    if found != case["calendar_after"]:
        problems.append(f"calendar should be {case['calendar_after']}, but is {found}")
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
        print(f"{result}  {case['name']:<46} {tokens:>6} tokens   tools: {', '.join(tools_used) or '-'}")
        for problem in problems:
            print(f"      -> {problem}")
        passed += not problems
        total_tokens += tokens

    print(f"\n{passed}/{len(CASES)} passed    {total_tokens:,} tokens in total\n")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
