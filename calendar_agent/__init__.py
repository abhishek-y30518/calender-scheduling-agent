"""calendar_agent - a calendar scheduling agent you talk to in plain English.

The package has two layers:

  - the core:  agent.py (the brain: the model, the prompt, the loop)
               tools.py (the hands: the database, and the only things the agent can DO)
  - the web:   web/server.py (FastAPI) and web/app.py (Streamlit), two faces for the same core

The core knows nothing about the web. Either face can be removed and the other still works.
"""
