"""
app.py - Layer 3: the user interface (Streamlit).
Run:  streamlit run app.py

The current user comes from CURRENT_USER_EMAIL in .env (default: John Doe).
To work as someone else, change that email and restart the app.
"""

import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

import calendar_db as cal
import calendar_queries as queries
import config
from agent import handle_message
from calendar_tools import execute_prepared_action

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger("calendar_agent.app")

st.set_page_config(page_title="Calendar Agent")

# ---------------- Startup checks: stop early with a clear message ----------------
problem = config.check_settings()
if problem:
    st.error(problem)
    st.stop()

try:
    current_user = queries.get_user(config.CURRENT_USER_EMAIL)
except Exception:
    logger.exception("Could not read the users table")
    st.error(
        "Could not read the users table. Check that the tables exist (see schema.sql)."
    )
    st.stop()

if current_user is None:  # the current user is not in the users table
    st.error(
        f"'{config.CURRENT_USER_EMAIL}' is not in the users table. "
        "Set CURRENT_USER_EMAIL in .env to a registered email and restart the app."
    )
    st.stop()

# ---------------- Session state (survives re-runs) ----------------
state = st.session_state
if "session_id" not in state:
    state.session_id = str(uuid.uuid4())
    state.history = []  # [{"role", "content", "source"}]
    state.llm_calls = 0
if "pending_actions" not in state:
    state.pending_actions = []

HISTORY_DIR = Path(config.HISTORY_DIR)
HISTORY_DIR.mkdir(exist_ok=True)


def as_markdown(text: str) -> str:
    """Streamlit reads $...$ as math. Escape $ so prices show correctly."""
    return text.replace("$", "\\$")


def trail_path() -> Path:
    return HISTORY_DIR / f"{state.session_id}.json"


def _now_stamp() -> str:
    return datetime.now(ZoneInfo(config.TIMEZONE)).strftime("%Y-%m-%d %H:%M:%S")


def save_trail(updated_on: str | None = None) -> None:
    now_str = updated_on or _now_stamp()
    path = trail_path()
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}

    trail = {
        "user": current_user.email,
        "created_on": existing.get("created_on")
        or existing.get("created_at")
        or now_str,
        "updated_on": now_str,
        "created_by": existing.get("created_by")
        or existing.get("user")
        or current_user.email,
        "updated_by": current_user.email,
        "messages": state.history,
    }
    path.write_text(json.dumps(trail, indent=2, ensure_ascii=False), encoding="utf-8")


def clear_conversation() -> None:
    """Start a fresh session while keeping the old session file in history/. Calendar is NOT touched."""
    state.session_id = str(uuid.uuid4())
    state.history = []
    state.pending_actions = []
    state.llm_calls = 0


def approve_pending_action() -> None:
    if not state.pending_actions:
        return
    action = state.pending_actions[0]
    try:
        result = execute_prepared_action(current_user, action)
    except Exception as exc:
        logger.exception("Approved calendar action failed validation")
        result = f"The action was not completed: {exc}"
    state.history.extend(
        [
            {
                "role": "user",
                "content": f"Approved: {action['preview']}",
                "source": "approval",
                "updated_by": current_user.email,
                "updated_on": _now_stamp(),
            },
            {
                "role": "assistant",
                "content": result,
                "source": "approval",
                "updated_by": current_user.email,
                "updated_on": _now_stamp(),
            },
        ]
    )
    state.pending_actions = []
    save_trail()


def reject_pending_action() -> None:
    if not state.pending_actions:
        return
    action = state.pending_actions.pop(0)
    state.history.extend(
        [
            {
                "role": "user",
                "content": f"Rejected: {action['preview']}",
                "source": "approval",
                "updated_by": current_user.email,
                "updated_on": _now_stamp(),
            },
            {
                "role": "assistant",
                "content": "No calendar changes were made.",
                "source": "approval",
                "updated_by": current_user.email,
                "updated_on": _now_stamp(),
            },
        ]
    )
    save_trail()


def handle_request(text: str) -> None:
    text = text.strip()
    if not text:
        st.warning("Please type a request.")
        return
    if len(text) > config.MAX_QUESTION_CHARS:
        st.error(
            f"Your request is too long (maximum {config.MAX_QUESTION_CHARS} characters)."
        )
        return

    user_stamp = _now_stamp()
    with st.spinner("Working on it..."):
        reply = handle_message(current_user, text, state.history, state.pending_actions)
    reply_stamp = _now_stamp()
    if reply.used_llm:
        state.llm_calls += 1

    source = "llm" if reply.used_llm else "rule"
    state.history.append(
        {
            "role": "user",
            "content": text,
            "source": source,
            "updated_by": current_user.email,
            "updated_on": user_stamp,
        }
    )
    state.history.append(
        {
            "role": "assistant",
            "content": reply.text,
            "source": source,
            "updated_by": current_user.email,
            "updated_on": reply_stamp,
        }
    )
    save_trail(reply_stamp)


# ---------------- The page ----------------
now = cal.now_local()
st.title("Calendar Agent")
st.caption(
    f"Working as {current_user.full_name} ({current_user.email}). "
    f"Today is {now:%A, %d %B %Y}, {now:%H:%M} ({config.TIMEZONE})."
)

with st.form("ask_form", clear_on_submit=True):
    user_request = st.text_area(
        "Your request",
        max_chars=config.MAX_QUESTION_CHARS,
        placeholder="e.g. Book a 30-min call with Sam tomorrow at 3pm",
    )
    submitted = st.form_submit_button("Send")

if submitted:
    handle_request(user_request)

turns = [
    (state.history[i], state.history[i + 1])
    for i in range(0, len(state.history) - 1, 2)
]
for q, a in reversed(turns):  # newest first
    with st.chat_message("user"):
        st.markdown(as_markdown(q["content"]))
    with st.chat_message("assistant"):
        st.markdown(as_markdown(a["content"]))
        if a.get("source") == "rule":
            st.caption("Answered instantly by a rule, without calling the LLM.")

if state.pending_actions:
    action = state.pending_actions[0]
    st.warning(action["preview"])
    approve_col, reject_col = st.columns(2)
    approve_col.button(
        "Approve and proceed", on_click=approve_pending_action, type="primary"
    )
    reject_col.button("Reject", on_click=reject_pending_action)

# Drawn after the request was handled, so it already shows any change
with st.sidebar:
    st.subheader(f"Your next {config.SIDEBAR_DAYS} days")
    st.caption("Read directly from the database, not from the LLM.")
    try:
        upcoming = queries.upcoming_meetings(current_user, config.SIDEBAR_DAYS)
        users = queries.list_users()
    except Exception:
        logger.exception("Could not read the calendar")
        upcoming, users = [], []
        st.error("Could not read the calendar database.")
    if upcoming:
        st.dataframe(
            [
                {
                    "ID": m.id,
                    "When": f"{m.start:%a %d %b, %H:%M}-{m.end:%H:%M}",
                    "Title": m.title,
                    "People": ", ".join(p.full_name for p in m.participants),
                }
                for m in upcoming
            ],
            hide_index=True,
        )
    else:
        st.write("Nothing booked.")
    with st.expander("Registered users"):
        st.dataframe(
            [{"Name": u.full_name, "Email": u.email} for u in users], hide_index=True
        )

    st.divider()
    st.write(f"Model: `{config.LLM_MODEL}`")
    st.write(f"LLM calls this session: {state.llm_calls}")
    st.button(
        "Clear conversation", on_click=clear_conversation, disabled=not state.history
    )
