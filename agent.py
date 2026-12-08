"""agent.py - the agent's brain: the model, its instructions, and the loop.

Three parts:

  1. The model    - which AI model we use, and where it lives
  2. The prompt   - the standing instructions, with a 14-day calendar in them
  3. The loop     - ask the model, run the tool it picks, show it the result, repeat

The big idea: the model decides WHAT to do; the tools (tools.py) decide WHETHER it is
allowed. The model never touches the calendar file itself.
"""

import os
from datetime import timedelta

from dotenv import load_dotenv
from openai import OpenAI

import tools

load_dotenv()  # read the secret key from the .env file


# =====================================================================
# 1. The model
# =====================================================================
#
# OpenAI's free, open model GPT-OSS 120B, run in the cloud by Groq (free tier). Groq offers
# the standard "OpenAI-compatible" API, so we talk to it with the official openai library.

MODEL = "openai/gpt-oss-120b"
GROQ_ADDRESS = "https://api.groq.com/openai/v1"
API_KEY = os.getenv("GROQ_API_KEY", "")  # the secret key, read from .env, never written here

MAX_STEPS = 5  # the most times round the loop for one message, so it can never run forever
HISTORY_MESSAGES = 10  # how many earlier chat messages the model sees again (its memory)


# =====================================================================
# 2. The prompt: the standing instructions
# =====================================================================

SYSTEM_PROMPT = """You are a calendar assistant. You can create, list and cancel events.
It is now {now}.

The next 14 days (look dates up here, never work them out yourself):
{days}
A weekday on its own ("Friday") means the soonest one in this list. "Next Monday" means
the soonest Monday after today.

Rules:
- Use the tools to read or change the calendar. Never say an event was saved or cancelled
  unless a tool said so.
- To book an event you need a day, a start time and a length. If the user did not say one
  of them, ask. If they give a bare hour like "3" without am or pm, ask which. Never guess.
- Make a short title from the user's words: "a 30-min call with Sam" -> "Call with Sam".
- To cancel, call cancel_event straight away. Do not ask for more details first: the tool
  tells you if more than one event matches.
- If a tool's answer starts with ERROR or CONFLICT, nothing was changed. Tell the user why
  in plain words, and name the conflicting event if there is one. If several events
  matched, list all of them and ask which one.
- You cannot invite people, make repeating events, use Google or Outlook calendars, or use
  other time zones. Say so politely and do not call a tool.
- Keep answers short and friendly."""


def system_prompt() -> str:
    """Built fresh for every message, so the model always knows today's date."""
    today = tools.now()
    days = [f"{today + timedelta(days=n):%A %Y-%m-%d}" for n in range(14)]  # "Monday 2026-12-07", ...
    days[0] += " (today)"
    days[1] += " (tomorrow)"
    return SYSTEM_PROMPT.format(now=f"{today:%A %d %B %Y, %H:%M}", days="\n".join(days))


# =====================================================================
# 3. The loop
# =====================================================================


def ask_model(messages: list[dict]):
    """Send the conversation and the tool menu to the model, and return its response."""
    if not API_KEY:
        raise RuntimeError("GROQ_API_KEY is missing. Add it to your .env file, then restart.")

    client = OpenAI(base_url=GROQ_ADDRESS, api_key=API_KEY, timeout=60, max_retries=2)
    return client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=tools.TOOL_MENU,
        temperature=0,  # always pick the most likely answer, so results are repeatable
    )


def run_agent(user_message: str, history: list[dict]) -> dict:
    """Answer one message from the user.

    history: the chat so far, as [{"role": "user" or "assistant", "content": "..."}].
        This is the agent's short-term memory. The events live in the calendar file.

    Returns a dict: the answer, the tools used, and the tokens used (sent and received).
    """
    messages = [{"role": "system", "content": system_prompt()}]
    messages += history[-HISTORY_MESSAGES:]
    messages.append({"role": "user", "content": user_message})

    result = {"answer": "", "tools_used": [], "input_tokens": 0, "output_tokens": 0}

    for _ in range(MAX_STEPS):
        response = ask_model(messages)
        if response.usage:  # add up the tokens for every call
            result["input_tokens"] += response.usage.prompt_tokens
            result["output_tokens"] += response.usage.completion_tokens
        reply = response.choices[0].message

        # No tool wanted: the model is talking to the user, so this is the final answer.
        if not reply.tool_calls:
            result["answer"] = (reply.content or "").strip() or "Sorry, could you say that again?"
            return result

        # The model wants tools. Keep its request in the conversation, run each tool, and
        # add each result, so on the next step the model can see what happened.
        messages.append(reply.model_dump(exclude_none=True))
        for call in reply.tool_calls:
            result["tools_used"].append(call.function.name)
            outcome = tools.run_tool(call.function.name, call.function.arguments)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": outcome})

    result["answer"] = "Sorry, that took too many steps, so I stopped. Please try a simpler request."
    return result
