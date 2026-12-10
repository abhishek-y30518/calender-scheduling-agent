"""server.py - the agent's web face, built with FastAPI. Run it from the project root with:

    uvicorn calendar_agent.web.server:app --reload

Then open http://127.0.0.1:8000 in a browser.

This is a second face for the same agent: app.py (Streamlit) still works. Both use the same
brain (calendar_agent.agent), the same hands and database (calendar_agent.tools), and the
same chat_history/ files, so a chat started in one can be read in the other.

Three parts:

  1. The chats     - load and save chat_history/<chat id>.json
  2. The API       - small JSON endpoints the web page calls
  3. The web page  - static/index.html, static/style.css and static/app.js

This file only moves data between the page and the agent. The thinking is in agent.py,
and the database and the actions are in tools.py.
"""

import json
import re
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from calendar_agent import agent, tools

HISTORY_FOLDER = Path("chat_history")
STATIC_FOLDER = Path(__file__).parent / "static"
CHAT_ID = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(-\d+)?$")  # e.g. 2026-12-08_17-51-48
MAX_MESSAGE = 500  # the longest message the user can send, as in app.py



@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Runs once when the server starts: make the tables and the registered users, if missing."""
    tools.create_database()
    yield


app = FastAPI(
    title="Calendar Agent", description="Book, list, move and cancel meetings in plain English.", lifespan=lifespan
)
chat_lock = threading.Lock()  # one message at a time, so two answers never write the same file at once


# =====================================================================
# 1. The chats: one JSON file per chat, the same format app.py writes
# =====================================================================


def chat_file(chat_id: str) -> Path:
    """Where a chat is saved. The ID is checked first, so it can never point outside the folder."""
    if not CHAT_ID.match(chat_id):
        raise HTTPException(status_code=404, detail="There is no chat with that ID.")
    return HISTORY_FOLDER / f"{chat_id}.json"


def load_chat(chat_id: str) -> dict:
    """Read a saved chat. A chat with no file yet is a new, empty one."""
    file = chat_file(chat_id)
    if not file.exists():
        return {
            "chat_id": chat_id,
            "user": tools.CURRENT_USER_EMAIL,
            "model": agent.MODEL,
            "total_tokens": 0,
            "messages": [],
        }
    return json.loads(file.read_text(encoding="utf-8"))


def save_chat(chat: dict) -> None:
    """Write the whole chat to its file. Called after every prompt and every answer."""
    HISTORY_FOLDER.mkdir(exist_ok=True)
    chat_file(chat["chat_id"]).write_text(json.dumps(chat, indent=2), encoding="utf-8")


def add_message(chat: dict, role: str, content: str, **details) -> dict:
    """Add one message to the chat, with the time, and save the chat file straight away."""
    message = {"role": role, "content": content, "time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", **details}
    chat["messages"].append(message)
    save_chat(chat)
    return message


def new_chat_id() -> str:
    """A new chat's ID is the time it started, which is also its file name."""
    chat_id = f"{datetime.now():%Y-%m-%d_%H-%M-%S}"
    n = 1
    while (HISTORY_FOLDER / f"{chat_id}.json").exists():  # two new chats in the same second
        chat_id = f"{datetime.now():%Y-%m-%d_%H-%M-%S}-{n}"
        n += 1
    return chat_id


# =====================================================================
# 2. The API: what the web page asks for
# =====================================================================


class Question(BaseModel):
    """What the page sends: the user's words."""

    message: str = Field(min_length=1, max_length=MAX_MESSAGE)


@app.get("/api/info")
def info() -> dict:
    """The header facts: today, who you are, the model, and the people you can meet."""
    with tools.open_database(read_only=True) as db:
        users = [dict(row) for row in db.execute("SELECT email, full_name FROM users ORDER BY full_name")]
    return {
        "now": f"{tools.now():%Y-%m-%d %H:%M}",
        "user_email": tools.CURRENT_USER_EMAIL,
        "model": agent.MODEL,
        "api_key_set": bool(agent.API_KEY),
        "users": users,
    }


@app.get("/api/meetings")
def meetings() -> list[dict]:
    """Every meeting that has not ended yet, read straight from the database."""
    with tools.open_database(read_only=True) as db:
        names = {row["email"]: row["full_name"] for row in db.execute("SELECT email, full_name FROM users")}
    upcoming = tools.upcoming_meetings()
    for meeting in upcoming:
        emails = [e for e in (meeting["participants"] or "").split(", ") if e]
        meeting["organizer_name"] = names.get(meeting["organizer_email"], meeting["organizer_email"])
        meeting["participants"] = [{"email": e, "full_name": names.get(e, e)} for e in emails]
    return upcoming


@app.get("/api/chats")
def list_chats() -> list[dict]:
    """Every saved chat, newest first, with its first question as a title."""
    chats = []
    for file in sorted(HISTORY_FOLDER.glob("*.json"), reverse=True):
        if not CHAT_ID.match(file.stem):
            continue
        try:
            chat = json.loads(file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue  # a broken file is skipped, never a crash
        first = next((m["content"] for m in chat.get("messages", []) if m["role"] == "user"), "")
        chats.append(
            {
                "chat_id": file.stem,
                "title": first[:60] or "Empty chat",
                "messages": len(chat.get("messages", [])),
                "total_tokens": chat.get("total_tokens", 0),
            }
        )
    return chats


@app.post("/api/chats")
def start_chat() -> dict:
    """Start a new chat. Its file is only written when the first message is sent."""
    return load_chat(new_chat_id())


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str) -> dict:
    """One saved chat, with every message."""
    if not chat_file(chat_id).exists():
        raise HTTPException(status_code=404, detail="There is no chat with that ID.")
    return load_chat(chat_id)


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str) -> dict:
    """Delete a saved chat's file. The meetings it booked stay in the calendar."""
    file = chat_file(chat_id)
    if not file.exists():
        raise HTTPException(status_code=404, detail="There is no chat with that ID.")
    file.unlink()
    return {"deleted": chat_id}


@app.post("/api/chats/{chat_id}/messages")
def send_message(chat_id: str, question: Question) -> dict:
    """Answer one message: save it, run the agent, save the answer, and send it back.

    A plain `def` (not `async def`), so FastAPI runs it in a worker thread and the slow
    model call never freezes the server for other requests.
    """
    words = question.message.strip()
    if not words:
        raise HTTPException(status_code=422, detail="The message is empty.")

    with chat_lock:
        chat = load_chat(chat_id)
        # The model only needs the words of the chat so far, not the times, tools and tokens.
        history = [{"role": m["role"], "content": m["content"]} for m in chat["messages"]]
        add_message(chat, "user", words)  # saved before the model even answers

        try:
            result = agent.run_agent(words, history)
        except Exception as error:  # e.g. no internet, a wrong key, or the service is down
            raise HTTPException(
                status_code=502, detail=f"The model could not answer, so nothing was changed. ({error})"
            )

        chat["total_tokens"] += result["input_tokens"] + result["output_tokens"]
        answer = add_message(chat, "assistant", result["answer"], **{k: v for k, v in result.items() if k != "answer"})

    return {"message": answer, "total_tokens": chat["total_tokens"]}


# =====================================================================
# 3. The web page
# =====================================================================

app.mount("/static", StaticFiles(directory=STATIC_FOLDER), name="static")


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC_FOLDER / "index.html")
