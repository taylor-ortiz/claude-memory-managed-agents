# Persistent Memory for Claude Agents — Companion Code

Companion repository for the blog post [*Persistent Memory for Claude Agents: What I Found After Three Days of Building*](https://www.anothercodingblog.com/p/persistent-memory-for-claude-agents).

A small end-to-end demo of [Claude Managed Agents](https://platform.claude.com/docs/en/managed-agents/overview) with persistent memory stores: a research-assistant agent that writes notes in one session, recalls them in another, and (in a third session) accidentally destroys them — at which point the platform's immutable versioning lets us recover the file byte-for-byte.

The repo includes:

- The agent, environment, and memory-store YAMLs (control plane)
- The runtime Python scripts that drive sessions and stream events (data plane)
- A small `memory_inspector.py` CLI for poking at the memory store: list, show, log, version, diff, restore
- A `monitor.py` script that generates five PNG charts visualizing the demo's audit trail and cost

If you want to follow the narrative end-to-end, read the post. The README below is just the practical setup.

---

## Prerequisites

- **Python 3.9+** (the demo was built on 3.9; later versions should work)
- **Homebrew** (macOS only, for installing the Anthropic CLI)
- **An Anthropic API key.** Get one at <https://console.anthropic.com>. Memory stores require API-key auth with per-token billing; a Claude Pro/Max subscription does not apply here.

## Setup

### 1. Clone and create a virtual environment

```bash
git clone <this-repo-url>
cd <this-repo-dir>
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Install the Anthropic CLI (`ant`)

```bash
brew install anthropics/tap/ant
xattr -d com.apple.quarantine "$(brew --prefix)/bin/ant" 2>/dev/null || true
ant --version
```

For Linux or non-Homebrew installs, see the [Anthropic CLI release page](https://github.com/anthropics/anthropic-cli/releases).

### 3. Configure your `.env`

```bash
cp .env.example .env
```

Edit `.env` and paste your `ANTHROPIC_API_KEY`. Leave the resource ID variables empty for now; you'll fill them in during step 4.

### 4. Create the persistent resources

The YAMLs in `agents/`, `environments/`, and `memory-stores/` are the source of truth for the resources you'll create in your Anthropic account. Run each command and paste the returned ID into your `.env`:

```bash
# Load .env into the shell so `ant` can authenticate
set -a && source .env && set +a

# Hello-world agent (used for the foundation smoke test)
ant beta:agents create < agents/hello-world.agent.yaml --transform id -r
# Paste output as HELLO_WORLD_AGENT_ID in .env

# Development environment (cloud, unrestricted networking)
ant beta:environments create < environments/dev.environment.yaml --transform id -r
# Paste output as DEV_ENV_ID in .env

# Research notes memory store
ant beta:memory-stores create < memory-stores/research-notes.memory-store.yaml --transform id -r
# Paste output as RESEARCH_NOTES_STORE_ID in .env

# Researcher agent (the one used for the three-session demo)
ant beta:agents create < agents/researcher.agent.yaml --transform id -r
# Paste output as RESEARCHER_AGENT_ID in .env
```

After all four commands, your `.env` should have an `ANTHROPIC_API_KEY` and four populated resource IDs.

---

## Running the demo

### Smoke test (foundation)

A minimal session against the hello-world agent. Confirms auth, session creation, and event streaming end-to-end.

```bash
.venv/bin/python -u scripts/hello_world_session.py
```

### The three research sessions

Each one creates a new session against the persistent `researcher` agent and the `research-notes` memory store. Run them in order to reproduce the demo's narrative arc.

```bash
# Session 1: write notes from scratch
.venv/bin/python -u scripts/research_session.py \
  "research CRDTs (Conflict-free Replicated Data Types) and take notes. Focus on what they are, the main families, and a few concrete examples. Cite sources."

# Session 2: recall (deliberately doesn't mention memory)
.venv/bin/python -u scripts/research_session.py \
  "What do you know about CRDTs? Specifically the difference between state-based and operation-based, and a couple concrete examples."

# Session 3: modify (the one that goes wrong in the post)
.venv/bin/python -u scripts/research_session.py \
  "Update your CRDT notes. Add a note about RGA (Replicated Growable Array) specifically: it's an operation-based sequence CRDT that uses unique identifiers per element to handle insertions in collaborative text editing."
```

Each session appends its session ID to `scripts/sessions.log` so the inspector and `monitor.py` can find them later. (The log is in `.gitignore` because it contains identifiers from your account.)

---

## Inspecting the memory store

`memory_inspector.py` is a small CLI that wraps the Anthropic SDK's memory-store endpoints. After running the sessions above, try:

```bash
# List all memories in the store
.venv/bin/python scripts/memory_inspector.py list

# Show the current content of a memory
.venv/bin/python scripts/memory_inspector.py show /crdts.md

# Git-log-style version history
.venv/bin/python scripts/memory_inspector.py log /crdts.md

# Show the full content of a specific historical version
.venv/bin/python scripts/memory_inspector.py version <memver_id>

# Unified diff between two versions
.venv/bin/python scripts/memory_inspector.py diff <memver_a> <memver_b>

# Restore a memory's content from a historical version (creates a new
# version attributed to api_actor; original audit log preserved)
.venv/bin/python scripts/memory_inspector.py restore <memver_id>
```

After Session 3's destructive overwrite, this is how you recover.

## Generating charts

```bash
.venv/bin/python scripts/monitor.py
```

Reads `scripts/sessions.log` plus the live memory store and writes five PNGs to `charts/`:

- `01-memory-growth.png` — total bytes and memory count over time
- `02-audit-timeline.png` — every version, by actor and operation
- `03-session-token-spend.png` — per-session token usage by category
- `04-cumulative-cost.png` — running API spend across all sessions
- `05-file-evolution.png` — content size of `/crdts.md` across versions

---

## Project structure

```
.
├── .env.example                  # template — copy to .env and fill in
├── README.md                     # this file
├── requirements.txt              # Python deps: anthropic, python-dotenv, matplotlib
├── agents/                       # control plane: persistent agent configs
│   ├── hello-world.agent.yaml
│   └── researcher.agent.yaml
├── environments/                 # control plane: sandbox container templates
│   └── dev.environment.yaml
├── memory-stores/                # control plane: persistent memory store configs
│   └── research-notes.memory-store.yaml
├── scripts/                      # data plane: runtime
│   ├── hello_world_session.py    # foundation smoke test
│   ├── research_session.py       # the demo runtime (takes a prompt as CLI arg)
│   ├── memory_inspector.py       # CLI for poking at the memory store
│   ├── monitor.py                # generates 5 PNG charts
│   └── probe_web_search.py       # optional probe for the web_search behavior gotcha
└── charts/                       # generated artifacts (regenerated by monitor.py)
```

---

## License

MIT.
