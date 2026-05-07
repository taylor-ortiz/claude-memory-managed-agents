"""
memory_inspector.py — inspect and recover the persistent research-notes
memory store.

Read-only subcommands:
  list                       — list all memories in the store
  show <path>                — show current content of a memory
  log <path>                 — git-log-style version history for a memory
  version <version_id>       — full content of a specific historical version
  diff <ver_a> <ver_b>       — unified diff between two versions

Mutating subcommands (use with care):
  restore <version_id>       — write the chosen version's content back as the
                               new head of its memory; creates a new memver
                               attributed to api_actor (host-side, not agent).

Examples:
  python scripts/memory_inspector.py list
  python scripts/memory_inspector.py show /crdts.md
  python scripts/memory_inspector.py log /crdts.md
  python scripts/memory_inspector.py version memver_01ABCDEFGHIJKLMNOPQRSTUV
  python scripts/memory_inspector.py diff memver_OLD memver_NEW
  python scripts/memory_inspector.py restore memver_01ABCDEFGHIJKLMNOPQRSTUV
"""

import argparse
import difflib
import os
import sys

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

STORE_ID = os.environ["RESEARCH_NOTES_STORE_ID"]
client = Anthropic()


def find_memory_by_path(path: str):
    """Look up a memory by its store-relative path. Returns the memory or None."""
    memories = client.beta.memory_stores.memories.list(memory_store_id=STORE_ID)
    for m in memories.data:
        if getattr(m, "type", None) == "memory" and m.path == path:
            return m
    return None


def cmd_list(_args) -> None:
    """List all memories in the store."""
    print(f"=== Memories in {STORE_ID} ===\n")
    print(f"{'PATH':<40} {'SIZE':>8}  {'VERSION_ID':<28} {'UPDATED'}")
    print("-" * 110)

    memories = client.beta.memory_stores.memories.list(memory_store_id=STORE_ID)

    count = 0
    for m in memories.data:
        # The list endpoint returns Memory or MemoryPrefix entries (the latter
        # for directory-like prefixes when listing hierarchically). We only
        # care about real memories here.
        if getattr(m, "type", None) != "memory":
            continue
        print(f"{m.path:<40} {m.content_size_bytes:>8}  {m.memory_version_id:<28} {m.updated_at}")
        count += 1

    plural = "y" if count == 1 else "ies"
    print(f"\n{count} memor{plural}.")


def cmd_show(args) -> None:
    """Show the full current content of a memory."""
    m = find_memory_by_path(args.path)
    if m is None:
        print(f"No memory found at path: {args.path}", file=sys.stderr)
        sys.exit(1)

    # retrieve defaults to view="full" — content is populated.
    full = client.beta.memory_stores.memories.retrieve(
        memory_id=m.id,
        memory_store_id=STORE_ID,
    )
    print(f"=== {full.path}  ({full.content_size_bytes} bytes, version {full.memory_version_id}) ===\n")
    print(full.content)


def cmd_log(args) -> None:
    """Git-log-style version history for a memory."""
    m = find_memory_by_path(args.path)
    if m is None:
        print(f"No memory found at path: {args.path}", file=sys.stderr)
        sys.exit(1)

    versions = client.beta.memory_stores.memory_versions.list(
        memory_store_id=STORE_ID,
        memory_id=m.id,
    )

    print(f"=== Version history for {m.path} ===\n")

    for v in versions.data:
        # actor.type is one of: session_actor, api_actor, user_actor.
        # session_actor carries session_id; api_actor carries api_key_id.
        actor_type = v.created_by.type
        actor_id = (
            getattr(v.created_by, "session_id", None)
            or getattr(v.created_by, "api_key_id", None)
            or "unknown"
        )

        redacted = " [REDACTED]" if v.redacted_by else ""

        print(f"version  {v.id}{redacted}")
        print(f"  operation:  {v.operation}")
        print(f"  by:         {actor_type} ({actor_id})")
        print(f"  at:         {v.created_at}")
        if v.content_size_bytes is not None:
            print(f"  size:       {v.content_size_bytes} bytes")
        if v.content_sha256:
            print(f"  sha256:     {v.content_sha256[:16]}…")
        print()


def cmd_version(args) -> None:
    """Show the full content of a specific historical version."""
    v = client.beta.memory_stores.memory_versions.retrieve(
        args.version_id,
        memory_store_id=STORE_ID,
    )

    actor_type = v.created_by.type
    actor_id = (
        getattr(v.created_by, "session_id", None)
        or getattr(v.created_by, "api_key_id", None)
        or "unknown"
    )

    print(f"=== {v.id}  ({v.path}) ===")
    print(f"operation:  {v.operation}")
    print(f"by:         {actor_type} ({actor_id})")
    print(f"at:         {v.created_at}")
    if v.content_size_bytes is not None:
        print(f"size:       {v.content_size_bytes} bytes")

    if v.redacted_by:
        print("\n[content REDACTED]")
        return

    print("\n--- content ---\n")
    print(v.content)


def cmd_diff(args) -> None:
    """Unified diff between two versions. Versions can be of the same memory
    or different memories; we just diff their content."""
    a = client.beta.memory_stores.memory_versions.retrieve(
        args.version_a,
        memory_store_id=STORE_ID,
    )
    b = client.beta.memory_stores.memory_versions.retrieve(
        args.version_b,
        memory_store_id=STORE_ID,
    )

    if a.redacted_by:
        print(f"Cannot diff: {a.id} is redacted (no content).", file=sys.stderr)
        sys.exit(1)
    if b.redacted_by:
        print(f"Cannot diff: {b.id} is redacted (no content).", file=sys.stderr)
        sys.exit(1)

    a_label = f"{a.id} ({a.path}, {a.content_size_bytes}B, {a.operation}, {a.created_at})"
    b_label = f"{b.id} ({b.path}, {b.content_size_bytes}B, {b.operation}, {b.created_at})"

    diff = difflib.unified_diff(
        (a.content or "").splitlines(keepends=True),
        (b.content or "").splitlines(keepends=True),
        fromfile=a_label,
        tofile=b_label,
        n=3,
    )
    output = "".join(diff)
    if not output:
        print(f"(no differences between {a.id} and {b.id})")
    else:
        print(output, end="")


def cmd_restore(args) -> None:
    """Restore a memory to the content of a chosen historical version.
    Creates a NEW version attributed to api_actor — original versions stay
    in the audit log (we don't delete history)."""
    v = client.beta.memory_stores.memory_versions.retrieve(
        args.version_id,
        memory_store_id=STORE_ID,
    )
    if v.redacted_by:
        print(f"Cannot restore from redacted version {v.id}.", file=sys.stderr)
        sys.exit(1)

    print(f"Restoring memory {v.memory_id} ({v.path}) from version {v.id}")
    print(f"  source: {v.operation} by {v.created_by.type} at {v.created_at}")
    print(f"  size:   {v.content_size_bytes} bytes")
    print()

    updated = client.beta.memory_stores.memories.update(
        v.memory_id,
        memory_store_id=STORE_ID,
        content=v.content,
    )
    print(f"Updated. New head version: {updated.memory_version_id}")
    print(f"Run `log {v.path}` to see the new version in the audit log.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect and recover the research-notes memory store.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List all memories")

    p_show = sub.add_parser("show", help="Show current content of a memory")
    p_show.add_argument("path", help="Memory path, e.g. /crdts.md")

    p_log = sub.add_parser("log", help="Version history of a memory")
    p_log.add_argument("path", help="Memory path, e.g. /crdts.md")

    p_version = sub.add_parser("version", help="Show content of a specific version")
    p_version.add_argument("version_id", help="Version ID, e.g. memver_01ABCDEFGHIJKLMNOPQRSTUV")

    p_diff = sub.add_parser("diff", help="Unified diff between two versions")
    p_diff.add_argument("version_a", help="Version ID of the 'from' side")
    p_diff.add_argument("version_b", help="Version ID of the 'to' side")

    p_restore = sub.add_parser("restore", help="Write a historical version's content back as the new head")
    p_restore.add_argument("version_id", help="Version ID to restore from")

    args = parser.parse_args()

    handlers = {
        "list": cmd_list,
        "show": cmd_show,
        "log": cmd_log,
        "version": cmd_version,
        "diff": cmd_diff,
        "restore": cmd_restore,
    }
    handlers[args.cmd](args)


if __name__ == "__main__":
    main()
