"""app.py - the agent's face: the web page. Run it with:  streamlit run app.py

This file only shows things and collects things. The thinking is in agent.py, and the
database and the actions are in tools.py.

Every chat is also saved as a JSON file in chat_history/, rewritten after every prompt
and every answer.
"""

import json
from datetime import datetime
from pathlib import Path

import streamlit as st

import agent
import tools

HISTORY_FOLDER = Path("chat_history")

st.set_page_config(page_title="Calendar Agent", page_icon="📅")
tools.create_database()  # make the tables and the registered users, if they are not there yet

# Streamlit re-runs this whole file on every click. session_state is the one place that
# survives between those runs, so the chat, its ID and the token total are kept there.
if "chat" not in st.session_state:
    st.session_state.chat = []  # every message: {"role", "content", "time"}, answers also keep tools and tokens
    st.session_state.chat_id = f"{datetime.now():%Y-%m-%d_%H-%M-%S}"  # also the history file's name
    st.session_state.total_tokens = 0


def save_chat() -> None:
    """Write the whole chat to chat_history/<chat id>.json. Called after every prompt and answer."""
    HISTORY_FOLDER.mkdir(exist_ok=True)
    chat = {
        "chat_id": st.session_state.chat_id,
        "user": tools.CURRENT_USER_EMAIL,
        "model": agent.MODEL,
        "total_tokens": st.session_state.total_tokens,
        "messages": st.session_state.chat,
    }
    history_file = HISTORY_FOLDER / f"{st.session_state.chat_id}.json"
    history_file.write_text(json.dumps(chat, indent=2), encoding="utf-8")


def add_message(role: str, content: str, **details) -> None:
    """Add one message to the chat, with the time, and save the chat file straight away."""
    message = {"role": role, "content": content, "time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", **details}
    st.session_state.chat.append(message)
    save_chat()


def show_details(message: dict) -> None:
    """The small grey line under an answer: which tools ran and how many tokens it cost."""
    used = ", ".join(call["tool"] for call in message["tool_calls"]) or "none"
    tokens_in, tokens_out = message["input_tokens"], message["output_tokens"]
    st.caption(f"Tools used: {used} · Tokens: {tokens_in} in + {tokens_out} out = {tokens_in + tokens_out}")


# ---------------- The chat ----------------

st.title("📅 Calendar Agent")
st.caption(f"Today is {tools.now():%A %d %B %Y, %H:%M}. You are {tools.CURRENT_USER_EMAIL}.")
if not agent.API_KEY:
    st.warning("GROQ_API_KEY is missing. Add it to your .env file, then restart.")

for message in st.session_state.chat:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant":
            show_details(message)

question = st.chat_input("e.g. Book a 30-min call with Sam tomorrow at 3pm", max_chars=500)
if question:
    # The model only needs the words of the chat so far, not the times, tools and tokens.
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.chat]

    with st.chat_message("user"):
        st.markdown(question)
    add_message("user", question)  # saved to the history file before the model even answers

    with st.chat_message("assistant"):
        try:
            with st.spinner("Thinking..."):
                result = agent.run_agent(question, history)
        except Exception as error:  # e.g. no internet, a wrong key, or the service is down
            st.error(f"The model could not answer, so nothing was changed. ({error})")
            st.stop()
        st.markdown(result["answer"])
        show_details(result)

    st.session_state.total_tokens += result["input_tokens"] + result["output_tokens"]
    add_message("assistant", result["answer"], **{k: v for k, v in result.items() if k != "answer"})


# ---------------- Sidebar: the model, the token total, and the calendar itself ----------------
# This part runs after the agent, so it always shows the latest numbers and meetings.

with st.sidebar:
    st.caption(f"Model: {agent.MODEL} (free tier on Groq)")
    st.metric("Tokens used in this chat", f"{st.session_state.total_tokens:,}")
    st.caption(f"Chat saved to {HISTORY_FOLDER / st.session_state.chat_id}.json")

    st.divider()
    st.subheader("Upcoming meetings")
    st.caption(f"Read straight from {tools.DB_FILE}")
    meetings = tools.upcoming_meetings()
    if meetings:
        st.dataframe(
            [
                {
                    "When": f"{m['start_at']} to {m['end_at'][-5:]}",
                    "Title": m["title"],
                    "Organizer": m["organizer_email"],
                    "Participants": m["participants"] or "",
                }
                for m in meetings
            ],
            hide_index=True,
        )
    else:
        st.write("Nothing booked.")

    if st.button("New chat", disabled=not st.session_state.chat):
        del st.session_state.chat  # the next run starts a new chat, with a new history file
        st.rerun()
