# Calendar Scheduling Agent

An AI agent that creates, lists and cancels events in a local calendar file, from plain
English such as *"Book a 30-min call with Sam tomorrow at 3pm"*.

**In scope:** create, list and cancel events in a local file.
**Out of scope:** Google/Outlook, inviting others, recurring events, multiple time zones.
The agent says so politely if asked.

> New to this? Read **[EXPLANATION.md](EXPLANATION.md)**. It walks through every file and
> every line in plain English, and explains why the project is built this way.

## Files

| File | Job |
|---|---|
| `tools.py` | **The hands.** The calendar file, the 3 tools and all the rules. No AI |
| `agent.py` | **The brain.** The model, the instructions (with a 14-day calendar), and the agent loop. Counts tokens |
| `app.py` | **The face.** The Streamlit page: chat, tokens, the real calendar |
| `test_tools.py` | **Safety checks.** 18 tests of our code. No AI, free, under 1 second |
| `evals.py` | **The exam.** 11 cases covering every acceptance criterion, with a real AI |
| `calendar.json` | The calendar's data. Created on the first booking |

## The model

`openai/gpt-oss-120b`, OpenAI's free, open model, run in the cloud on **Groq's free tier**.
It needs `GROQ_API_KEY` in `.env` ([get one free](https://console.groq.com/keys)).
Groq speaks the standard OpenAI-compatible API, so we use the official `openai` library.

## Setup and run

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then add your Groq key
streamlit run app.py
```

## Tests and evals

```bash
pytest                                       # tests: do the rules in our code work?
python evals.py                              # evals: does the AI do the right thing?
```

Tests check **our code** (no AI, same answer every time). Evals check **the AI**: real
sentences to a real model, then we look at what is in the calendar file afterwards.
Both use a throw-away calendar and a frozen clock (Monday 7 Dec 2026, 09:00).

## How it works

```
 You type a message
        │
        ▼
 ┌──────────────── the agent loop (agent.py, run_agent) ────────────────┐
 │ 1. Send the model: system prompt (today + the next 14 dates) + last   │
 │    10 chat messages + your message + the tool menu                    │
 │ 2. The model replies with EITHER text ─────────────► answer, done     │
 │                          OR "run create_event(...)"                   │
 │ 3. tools.py runs it: checks the rules, reads/writes calendar.json     │
 │ 4. Add the result to the conversation, go back to 1 (max 5 times)     │
 └───────────────────────────────────────────────────────────────────────┘
```

**The model decides *what* to do. The tools decide *whether* it is allowed.**

The model never does date arithmetic: it looks dates up in the 14-day list and sends them
as `2026-12-08` and `15:00`. The tools check the format, so a mistake is refused, not saved.

| Tool | Does | Rules enforced in code |
|---|---|---|
| `create_event(title, day, start_time, duration_minutes)` | Books one event | Real date and time; not in the past; no overlap (names the clash) |
| `list_events(day)` | Lists one day | Only events that start on that day |
| `cancel_event(title, day)` | Cancels one event | Exactly one match, or nothing is cancelled and all matches are listed |

## Acceptance criteria

| Criterion | Enforced by | Test | Eval |
|---|---|---|---|
| "Book a 30-min call with Sam tomorrow at 3pm" saves the right date and time | the 14-day list, `create_event` | `test_create_saves_the_right_date_and_time` | AC1 (2 cases) |
| "What's on Friday?" lists only Friday's events | `list_events` | `test_list_shows_only_that_day` | AC2 |
| Overlap returns a conflict message and saves nothing | `create_event` | `test_overlap_is_refused_...` | AC3 |
| "Cancel the call with Sam" removes it; two matches → lists both, cancels neither | `cancel_event` | `test_cancel_...` (4 tests) | AC4 (3 cases) |
| Booking in the past is rejected | `create_event` | `test_booking_in_the_past_is_refused` | AC5 (2 cases) |

## Eval results

| Model | Score | Tokens for all 11 cases |
|---|---|---|
| `openai/gpt-oss-120b` (Groq) | 11/11 (twice in a row) | 18,933 |

## Challenges and how they were solved

| Challenge | Fix |
|---|---|
| Earlier versions were hard to explain (a custom 845-line form-filling agent, then 8 files) | Cut to the stated scope; standard tool-calling loop; hands / brain / face files |
| The model asked "which day?" instead of trying to cancel, so it never listed both matches | One line in the system prompt: call `cancel_event` straight away |
| 60 lines of date and time parsing (with a regex) were the hardest code to explain | Replaced by a 14-day calendar in the instructions: the model looks dates up instead of calculating |
| With two Fridays in that list, the model asked "which Friday?" | One line: a weekday on its own means the soonest one |
| `qwen/qwen3.8-27b` produced garbled tool calls (5/10) | Left out; the evals told us which model to trust |
| Gemma 4 E4B (Hugging Face) could not run for free here: full size needs ~16 GB of memory (the laptop has 8 GB), and Hugging Face hosts Gemma 4 only through paid providers | Kept one free model, GPT-OSS 120B on Groq, which passes every eval |

## Known limits / next steps

- "next Friday" means the soonest Friday. Some people mean the Friday of next week.
- Dates more than 14 days away work only if the user gives the actual date.
- No moving events yet (cancel and re-book instead).
- Run each eval several times per model to measure consistency.
