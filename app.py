"""app.py - the agent's face: the web page. Run it with:  streamlit run app.py

This file only shows things and collects things. The thinking is in agent.py, and the
actions are in tools.py.
"""

import streamlit as st

import agent
import tools

st.set_page_config(page_title="Calendar Agent", page_icon="📅")

# Streamlit re-runs this whole file on every click. session_state is the one place that
# survives between those runs, so the chat and the token total are kept there.
if "chat" not in st.session_state:
    st.session_state.chat = []  # every message: {"role", "content"}, and answers also keep their tools and tokens
    st.session_state.total_tokens = 0


def show_details(message: dict) -> None:
    """The small grey line under an answer: which tools ran and how many tokens it cost."""
    used = ", ".join(message["tools_used"]) or "none"
    tokens_in, tokens_out = message["input_tokens"], message["output_tokens"]
    st.caption(f"Tools used: {used} · Tokens: {tokens_in} in + {tokens_out} out = {tokens_in + tokens_out}")


# ---------------- The chat ----------------

st.title("📅 Calendar Agent")
st.caption(f"Today is {tools.now():%A %d %B %Y, %H:%M}. I can create, list and cancel events.")
if not agent.API_KEY:
    st.warning("GROQ_API_KEY is missing. Add it to your .env file, then restart.")

for message in st.session_state.chat:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant":
            show_details(message)

question = st.chat_input("e.g. Book a 30-min call with Sam tomorrow at 3pm", max_chars=500)
if question:
    with st.chat_message("user"):
        st.markdown(question)

    # The model only needs the words of the chat so far, not the tool and token details.
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.chat]

    with st.chat_message("assistant"):
        try:
            with st.spinner("Thinking..."):
                result = agent.run_agent(question, history)
        except Exception as error:  # e.g. no internet, a wrong key, or the service is down
            st.error(f"The model could not answer, so nothing was changed. ({error})")
            st.stop()
        st.markdown(result["answer"])
        show_details(result)

    st.session_state.chat.append({"role": "user", "content": question})
    st.session_state.chat.append({"role": "assistant", "content": result["answer"], **result})
    st.session_state.total_tokens += result["input_tokens"] + result["output_tokens"]


# ---------------- Sidebar: the model, the token total, and the calendar itself ----------------
# This part runs after the agent, so it always shows the latest numbers and events.

with st.sidebar:
    st.caption(f"Model: {agent.MODEL} (free tier on Groq)")
    st.metric("Tokens used in this chat", f"{st.session_state.total_tokens:,}")

    st.divider()
    st.subheader("Upcoming events")
    st.caption(f"Read straight from {tools.CALENDAR_FILE}")
    events = tools.upcoming_events()
    if events:
        st.dataframe(
            [
                {"When": f"{tools.start_of(e):%a %d %b, %H:%M}-{tools.end_of(e):%H:%M}", "Title": e["title"]}
                for e in events
            ],
            hide_index=True,
        )
    else:
        st.write("Nothing booked.")

    if st.button("Clear chat", disabled=not st.session_state.chat):
        st.session_state.chat = []
        st.session_state.total_tokens = 0
        st.rerun()
