"""
probe_web_search.py — isolate whether web_search actually returns content.

Sends a tiny, specific search query to the hello-world agent (no memory store
involved) and dumps the FULL raw event for any agent.tool_use and
agent.tool_result events, so we can see every field including any we might
have missed in the pretty-printer.
"""

import os
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()

client = Anthropic()

session = client.beta.sessions.create(
    agent=os.environ["HELLO_WORLD_AGENT_ID"],
    environment_id=os.environ["DEV_ENV_ID"],
    title="probe: web_search behavior",
)
print(f"Session: {session.id}\n")

with client.beta.sessions.events.stream(session_id=session.id) as stream:
    client.beta.sessions.events.send(
        session_id=session.id,
        events=[{
            "type": "user.message",
            "content": [{
                "type": "text",
                "text": "Use web_search to find the homepage URL of Anthropic. Just one search, then tell me what URL you found.",
            }],
        }],
    )

    for event in stream:
        if event.type in ("agent.tool_use", "agent.tool_result"):
            print(f"=== {event.type} ===")
            print(event.model_dump_json(indent=2))
            print()
        elif event.type == "agent.message":
            for b in event.content:
                if getattr(b, "type", None) == "text":
                    print(f"AGENT: {b.text}\n")
        elif event.type == "session.status_terminated":
            break
        elif event.type == "session.status_idle":
            if event.stop_reason and event.stop_reason.type == "requires_action":
                continue
            break
