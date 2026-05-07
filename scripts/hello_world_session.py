"""
hello_world_session.py — minimal smoke test of the Managed Agents runtime.

Loads the persistent agent + environment IDs from .env (created once via `ant`),
opens a session against them, sends a single user message, and streams events
back until the agent goes idle.

The point of this script: prove the full Agent -> Session -> event-stream loop
works end-to-end before we add memory stores into the picture.
"""

import os
from dotenv import load_dotenv
from anthropic import Anthropic

# 1. Setup ---------------------------------------------------------------
# load_dotenv() reads .env from the current directory and pushes the values
# into os.environ. Must run before reading os.environ values that come from .env.
load_dotenv()

AGENT_ID = os.environ["HELLO_WORLD_AGENT_ID"]
ENV_ID = os.environ["DEV_ENV_ID"]

# Anthropic() with no args picks up ANTHROPIC_API_KEY from the environment.
client = Anthropic()


# 2. Create a session ----------------------------------------------------
# Sessions are the per-run, dynamic side of Managed Agents. They reference a
# pre-created agent (by ID) and pre-created environment (by ID). We never call
# agents.create() in this script — that's a one-time setup step done via `ant`.
session = client.beta.sessions.create(
    agent=AGENT_ID,
    environment_id=ENV_ID,
    title="hello-world smoke test",
)
print(f"\n=== Session created ===")
print(f"  id:     {session.id}")
print(f"  status: {session.status}")


# 3. Open the event stream BEFORE sending the kickoff --------------------
# Stream-first ordering: SSE streams only deliver events that occur after
# they open. Open the stream first, then send. Otherwise early events arrive
# buffered in one batch and you lose real-time visibility.
print("\n=== Streaming events ===")
with client.beta.sessions.events.stream(session_id=session.id) as stream:

    # 4. Send the kickoff message ----------------------------------------
    client.beta.sessions.events.send(
        session_id=session.id,
        events=[{
            "type": "user.message",
            "content": [{
                "type": "text",
                "text": (
                    "Hi! Two quick questions: "
                    "(1) What tools do you have access to? "
                    "(2) What is today's date? Use web_search to find out."
                ),
            }],
        }],
    )

    # 5. Consume the event stream ----------------------------------------
    for event in stream:
        print(f"\n[{event.type}]")

        if event.type == "agent.message":
            for block in event.content:
                if getattr(block, "type", None) == "text":
                    print(f"  → {block.text}")

        elif event.type == "user.message":
            # Sent events echo back on the stream. Surface a preview so we
            # can see the round-trip but don't dump the full text again.
            for block in event.content:
                if getattr(block, "type", None) == "text":
                    preview = block.text[:80]
                    print(f"  ← (echo) {preview}{'...' if len(block.text) > 80 else ''}")

        elif event.type == "agent.thinking":
            # By default, thinking events arrive without their text content.
            # To see summarized thinking, set thinking={"type": "adaptive",
            # "display": "summarized"} on the agent (or pass it on the session).
            print("  (thinking — content omitted by default)")

        elif event.type == "agent.tool_use":
            print(f"  tool: {event.name}")
            print(f"  input: {event.input}")
            print(f"  permission: {event.evaluated_permission}")

        elif event.type == "agent.tool_result":
            if not event.content:
                print(f"  (empty result; is_error={event.is_error})")
            else:
                preview = str(event.content)[:200]
                ellipsis = "..." if len(str(event.content)) > 200 else ""
                print(f"  is_error: {event.is_error}")
                print(f"  content: {preview}{ellipsis}")

        elif event.type == "span.model_request_end":
            # Per-call token usage. Sum these across spans for session cost.
            u = event.model_usage
            print(
                f"  tokens: input={u.input_tokens} output={u.output_tokens} "
                f"cache_create={u.cache_creation_input_tokens} "
                f"cache_read={u.cache_read_input_tokens}"
            )

        # Break gate: don't break on bare session.status_idle. The session
        # goes idle transiently between operations (parallel tools, waiting
        # for tool confirmations, custom tool results). Only break when idle
        # with a terminal stop_reason, or when the session terminates outright.
        if event.type == "session.status_terminated":
            print("\n=== Session terminated ===")
            break

        if event.type == "session.status_idle":
            stop_type = event.stop_reason.type if event.stop_reason else None

            if stop_type == "requires_action":
                # Waiting on us (custom_tool_result or tool_confirmation).
                # Hello-world doesn't expect this, but a real client would
                # handle the pending action and continue the loop.
                continue

            print(f"\n=== Idle (stop_reason: {stop_type}) ===")
            break

print("\nDone.")
