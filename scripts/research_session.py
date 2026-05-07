"""
research_session.py — runs a research session against the persistent
research-notes memory store.

Usage:
    python scripts/research_session.py "research CRDTs and take notes"
    python scripts/research_session.py "what do you know about CRDTs?"

Each invocation creates a NEW session against the persistent `researcher`
agent and `dev` environment, mounts the `research-notes` memory store at
/mnt/memory/research-notes/, sends the prompt, and streams events until idle.

Session IDs are appended to scripts/sessions.log for later inspection.
"""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

AGENT_ID = os.environ["RESEARCHER_AGENT_ID"]
ENV_ID = os.environ["DEV_ENV_ID"]
STORE_ID = os.environ["RESEARCH_NOTES_STORE_ID"]

SESSIONS_LOG = Path(__file__).parent / "sessions.log"


def log_session(session_id: str, prompt: str) -> None:
    """Append session_id + prompt + timestamp to sessions.log so the inspector
    can find what to look at later."""
    ts = datetime.now(timezone.utc).isoformat()
    SESSIONS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with SESSIONS_LOG.open("a") as f:
        f.write(f"{ts}\t{session_id}\t{prompt[:120]}\n")


def main() -> None:
    if len(sys.argv) < 2:
        print(
            "Usage: python scripts/research_session.py 'your prompt'",
            file=sys.stderr,
        )
        sys.exit(1)

    prompt = " ".join(sys.argv[1:])

    client = Anthropic()

    # Create the session, mounting the persistent memory store. The agent
    # definition itself has no reference to this store — the binding lives
    # here, in the session's `resources` array.
    session = client.beta.sessions.create(
        agent=AGENT_ID,
        environment_id=ENV_ID,
        resources=[
            {
                "type": "memory_store",
                "memory_store_id": STORE_ID,
                "access": "read_write",
            }
        ],
        title=f"research: {prompt[:60]}",
    )
    print("\n=== Session created ===")
    print(f"  id:     {session.id}")
    print(f"  status: {session.status}")
    print(f"  store:  {STORE_ID} mounted at /mnt/memory/research-notes/ (read_write)")

    log_session(session.id, prompt)

    # Track token usage across the whole session for cost visibility.
    total_input = 0
    total_output = 0
    total_cache_create = 0
    total_cache_read = 0

    print("\n=== Streaming events ===")
    with client.beta.sessions.events.stream(session_id=session.id) as stream:
        client.beta.sessions.events.send(
            session_id=session.id,
            events=[
                {
                    "type": "user.message",
                    "content": [{"type": "text", "text": prompt}],
                }
            ],
        )

        for event in stream:
            print(f"\n[{event.type}]")

            if event.type == "agent.message":
                for block in event.content:
                    if getattr(block, "type", None) == "text":
                        print(f"  → {block.text}")

            elif event.type == "user.message":
                for block in event.content:
                    if getattr(block, "type", None) == "text":
                        preview = block.text[:80]
                        ellipsis = "..." if len(block.text) > 80 else ""
                        print(f"  ← (echo) {preview}{ellipsis}")

            elif event.type == "agent.thinking":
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
                u = event.model_usage
                total_input += u.input_tokens
                total_output += u.output_tokens
                total_cache_create += u.cache_creation_input_tokens
                total_cache_read += u.cache_read_input_tokens
                print(
                    f"  tokens: input={u.input_tokens} output={u.output_tokens} "
                    f"cache_create={u.cache_creation_input_tokens} "
                    f"cache_read={u.cache_read_input_tokens}"
                )

            if event.type == "session.status_terminated":
                print("\n=== Session terminated ===")
                break

            if event.type == "session.status_idle":
                stop_type = event.stop_reason.type if event.stop_reason else None
                if stop_type == "requires_action":
                    continue
                print(f"\n=== Idle (stop_reason: {stop_type}) ===")
                break

    print("\n=== Session totals ===")
    print(f"  input tokens:        {total_input}")
    print(f"  output tokens:       {total_output}")
    print(f"  cache create tokens: {total_cache_create}")
    print(f"  cache read tokens:   {total_cache_read}")
    print(f"  session id (for inspector): {session.id}")


if __name__ == "__main__":
    main()
