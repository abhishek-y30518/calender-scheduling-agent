"""LLM adapter for tool-assisted calendar requests."""

import logging
from dataclasses import dataclass
from typing import Any

import openai
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

import calendar_db as cal
import config
from calendar_tools import get_calendar_tools

logger = logging.getLogger("calendar_agent.agent")

SYSTEM_PROMPT = """You are a calendar assistant. Today is {today}; the calendar timezone is {timezone}.
Interpret natural-language dates and times yourself. Use YYYY-MM-DD dates and 24-hour HH:MM times in tool calls; ask when a date or time is ambiguous.
Use only the supplied calendar tools for calendar facts and actions.
The tools are scoped to the current registered user. Use read tools to gather calendar facts and check attendee details when needed.
Ask a concise clarification question when required details are missing or ambiguous.
For a requested booking, update, or cancellation, use the matching prepare tool to show the exact proposed change. Prepare tools only stage a preview: they do not validate business rules or write data.
Never claim a preview is validated or say a change succeeded before the person approves it in the app. A human approval is required for every write.
If a tool reports a validation error, explain it clearly and ask for corrected details. Do not retry a failed write with invented or altered values.
If the approved write is rejected by calendar rules, explain the returned error and ask for corrected details. Do not retry with invented values.
If the user asks for multiple unrelated actions at once, ask which to do first.
Do not expose database internals or attempt arbitrary SQL. Keep replies concise."""


@dataclass
class Reply:
    text: str
    used_llm: bool = True


def make_llm() -> ChatOpenAI:
    return ChatOpenAI(
        base_url=config.LLM_BASE_URL,
        api_key=config.LLM_API_KEY,
        model=config.LLM_MODEL,
        temperature=config.LLM_TEMPERATURE,
        timeout=config.LLM_TIMEOUT_SECONDS,
        max_retries=config.LLM_MAX_RETRIES,
    )


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        ).strip()
    return str(content).strip()


def handle_message(
    user: Any,
    message: str,
    history: list[dict[str, str]] | None = None,
    pending_actions: list[dict[str, Any]] | None = None,
) -> Reply:
    """Call the LLM with scoped tools and return its final response."""
    tools = get_calendar_tools(
        user, pending_actions if pending_actions is not None else []
    )
    tool_map = {calendar_tool.name: calendar_tool for calendar_tool in tools}
    conversation = [
        SystemMessage(
            SYSTEM_PROMPT.format(
                today=cal.now_local().date().isoformat(), timezone=config.TIMEZONE
            )
        )
    ]
    for item in (history or [])[-16:]:
        if item.get("role") == "user":
            conversation.append(HumanMessage(item["content"]))
        elif item.get("role") == "assistant":
            conversation.append(AIMessage(item["content"]))
    conversation.append(HumanMessage(message))

    try:
        model = make_llm().bind_tools(tools)
        for _ in range(8):
            response = model.invoke(conversation)
            conversation.append(response)
            calls = response.tool_calls
            if not calls:
                text = _text(response.content)
                return Reply(
                    text or "I couldn't complete that request. Please try again."
                )

            for call in calls:
                tool_id = call["id"]
                if len(calls) > 1:
                    result = "Use one calendar tool at a time to avoid mixing actions."
                else:
                    calendar_tool = tool_map.get(call["name"])
                    if calendar_tool is None:
                        result = "That calendar operation is not available."
                    else:
                        try:
                            result = str(calendar_tool.invoke(call["args"]))
                        except Exception as exc:
                            logger.info("Calendar tool rejected request: %s", exc)
                            result = f"The calendar operation failed safely: {exc}"
                conversation.append(ToolMessage(content=result, tool_call_id=tool_id))
        return Reply("I couldn't complete that request in one turn. Please try again.")
    except openai.RateLimitError:
        return Reply(
            "The free LLM rate limit was reached. Please wait a minute and try again."
        )
    except openai.AuthenticationError:
        return Reply(
            "The LLM API key was rejected. Check LLM_API_KEY in your .env file."
        )
    except openai.APIConnectionError:
        return Reply("Could not reach the LLM service. Please try again.")
    except Exception:
        logger.exception("Could not process the calendar request")
        return Reply("Sorry, I couldn't process that request. Please try again.")
