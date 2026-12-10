"""agent.py - the agent's brain: the model, its instructions, and the loop.

Three parts:

  1. The model    - which AI model we use, and where it lives
  2. The prompt   - the standing instructions: today's date, a 14-day calendar, the
                    database's tables (its "metadata"), and every rule the model must check
  3. The loop     - ask the model, run the tool it picks, show it the result, repeat

The big idea: the model does ALL the thinking AND all the checking. It reads the database
with its own SQL, decides whether a meeting is allowed, and only then calls a write tool.
The write tools (tools.py) do exactly what they are told and check nothing.
"""

import os
from datetime import timedelta

from dotenv import load_dotenv
from openai import OpenAI

from calendar_agent import tools

load_dotenv()  # read the secret key from the .env file


# =====================================================================
# 1. The model
# =====================================================================
#
# OpenAI's free, open model GPT-OSS 120B, run in the cloud by Groq (free tier). Groq offers
# the standard "OpenAI-compatible" API, so we talk to it with the official openai library.

MODEL = "openai/gpt-oss-120b"
GROQ_ADDRESS = "https://api.groq.com/openai/v1"
API_KEY = os.getenv(
    "GROQ_API_KEY", ""
)  # the secret key, read from .env, never written here

MAX_STEPS = (
    8  # the most times round the loop for one message, so it can never run forever
)
HISTORY_MESSAGES = (
    10  # how many earlier chat messages the model sees again (its memory)
)


# =====================================================================
# 2. The prompt: the standing instructions
# =====================================================================

SYSTEM_PROMPT = """You are a calendar assistant. You can book, list, move and cancel meetings.
It is now {now}.
You are helping the user whose email is {user_email}. They organize every meeting they book.
"Their calendar" means every meeting they organize OR are a participant in.

The next 14 days (look dates up here, never work them out yourself):
{days}
A weekday on its own ("Friday") means the soonest one in this list. "Next Monday" means
the soonest Monday after today.

THE DATABASE (SQLite). These are its tables:
{schema}
Times are text like '2026-12-08 15:00', so they compare correctly with < and >.

HOW TO WORK
- To read anything, write ONE SELECT query and run it with run_sql_query. Never guess
  what is in the database.
- create_meeting, update_meeting and cancel_meeting check NOTHING. You are the only check.
  Before every write, use run_sql_query to make these checks. If any check fails, do NOT
  write anything:
  1. People: every person the user names must be in the users table (search full_name,
     e.g. full_name LIKE '%Sam%'). Use their email. If a name matches nobody, say so. If it
     matches more than one user, ask which one. Never invent an email.
  2. Time: the start must be later than now, and the end later than the start.
  3. Clashes: nobody attending (the organizer and every participant) may already be in a
     meeting that overlaps. Two meetings overlap when each starts before the other ends.
     One that ends exactly when another starts is fine. A person is "in" a meeting if they
     organize it or are a participant. When moving a meeting, ignore that meeting itself.
     For example, to check a new 15:00-15:30 meeting for two people:
       SELECT m.id, m.title, m.start_at, m.end_at FROM meetings m
       WHERE m.start_at < '2026-12-08 15:30' AND m.end_at > '2026-12-08 15:00'
         AND (m.organizer_email IN ('a@example.com', 'b@example.com')
              OR m.id IN (SELECT meeting_id FROM meeting_participants
                          WHERE user_email IN ('a@example.com', 'b@example.com')))
  4. Moving or cancelling: the meeting must be an upcoming one organized by {user_email}.
     If the user's words match more than one meeting, list ALL of them and ask which one.
     Never pick one yourself.
- If a check fails, tell the user why in plain words. For a clash, name the clashing
  meeting with its title and time.
- To book you need a day, a start time and a length. If one is missing, ask. If the user
  gives a bare hour like "3" without am or pm, ask which. Never guess.
- Make a short title from the user's words: "a 30-min call with Sam" -> "Call with Sam".
- Never say a meeting was booked, moved or cancelled unless a write tool said so.
- You cannot use Google or Outlook calendars, make repeating meetings, or use other time
  zones. Say so politely and do not call a tool.
- Keep answers short and friendly. Write times like "Tue 08 Dec, 15:00-15:30".
Note: You only do operation related to scheduling a meeting other than this is not allowed. If the user asks you to do something else, politely decline and say you can only help with scheduling meetings.
"""


def system_prompt() -> str:
    """Built fresh for every message, so the model always knows today's date."""
    today = tools.now()
    days = [
        f"{today + timedelta(days=n):%A %Y-%m-%d}" for n in range(14)
    ]  # "Monday 2026-12-07", ...
    days[0] += " (today)"
    days[1] += " (tomorrow)"
    return SYSTEM_PROMPT.format(
        now=f"{today:%A %d %B %Y, %H:%M}",
        user_email=tools.CURRENT_USER_EMAIL,
        days="\n".join(days),
        schema=tools.SCHEMA.strip(),
    )


# =====================================================================
# 3. The loop: ask, act, look, repeat
# =====================================================================


def ask_model(messages: list[dict]):
    """Send the conversation and the tool menu to the model, and return its response."""
    if not API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY is missing. Add it to your .env file, then restart."
        )

    client = OpenAI(base_url=GROQ_ADDRESS, api_key=API_KEY, timeout=60, max_retries=5)
    return client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=tools.TOOL_MENU,
        temperature=0,  # always pick the most likely answer, so results are repeatable
    )


def run_agent(user_message: str, history: list[dict]) -> dict:
    """Answer one message from the user.

    history: the chat so far, as [{"role": "user" or "assistant", "content": "..."}].
        This is the agent's short-term memory. The meetings live in the database.

    Returns a dict: the answer, every tool call (tool, arguments, result), and the tokens used.
    """
    messages = [{"role": "system", "content": system_prompt()}]
    messages += history[-HISTORY_MESSAGES:]
    messages.append({"role": "user", "content": user_message})

    result = {"answer": "", "tool_calls": [], "input_tokens": 0, "output_tokens": 0}

    for _ in range(MAX_STEPS):
        response = ask_model(messages)
        if response.usage:  # add up the tokens for every call
            result["input_tokens"] += response.usage.prompt_tokens
            result["output_tokens"] += response.usage.completion_tokens
        reply = response.choices[0].message

        # No tool wanted: the model is talking to the user, so this is the final answer.
        if not reply.tool_calls:
            result["answer"] = (
                reply.content or ""
            ).strip() or "Sorry, could you say that again?"
            return result

        # The model wants tools. Keep its request in the conversation, run each tool, and
        # add each result, so on the next step the model can see what happened.
        messages.append(reply.model_dump(exclude_none=True))
        for call in reply.tool_calls:
            outcome = tools.run_tool(call.function.name, call.function.arguments)
            result["tool_calls"].append(
                {
                    "tool": call.function.name,
                    "arguments": call.function.arguments,
                    "result": outcome,
                }
            )
            messages.append(
                {"role": "tool", "tool_call_id": call.id, "content": outcome}
            )

    result["answer"] = (
        "Sorry, that took too many steps, so I stopped. Please try a simpler request."
    )
    return result
