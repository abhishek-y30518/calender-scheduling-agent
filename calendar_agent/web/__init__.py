"""calendar_agent.web - the two web faces for the agent.

  - server.py  the FastAPI version: JSON endpoints plus the static/ page (run with uvicorn)
  - app.py     the Streamlit version: one script that is both the page and its logic

Both use the same core (calendar_agent.agent and calendar_agent.tools) and the same
chat_history/ files, so a chat started in one can be read in the other.
"""
