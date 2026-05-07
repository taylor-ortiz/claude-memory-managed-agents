"""
monitor.py — generate observability charts for the research-notes memory
store and our research sessions.

Reads:
  - scripts/sessions.log   (list of session IDs we've run)
  - the memory store          (memories + their version history)
  - per-session events        (for token usage on each model call)

Writes:
  - charts/01-memory-growth.png
  - charts/02-audit-timeline.png
  - charts/03-session-token-spend.png
  - charts/04-cumulative-cost.png
  - charts/05-file-evolution.png
"""

import os
from datetime import datetime
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

STORE_ID = os.environ["RESEARCH_NOTES_STORE_ID"]
client = Anthropic()

# Sonnet 4.6 pricing per 1M tokens.
PRICE_INPUT = 3.00
PRICE_OUTPUT = 15.00
PRICE_CACHE_CREATE = PRICE_INPUT * 1.25  # 1.25x for 5-minute TTL writes
PRICE_CACHE_READ = PRICE_INPUT * 0.10    # 0.10x for cache reads

CHARTS_DIR = Path("charts")
SESSIONS_LOG = Path("scripts/sessions.log")


# ---------- data loading ----------

def load_sessions() -> list[dict]:
    """Load each session listed in sessions.log and aggregate token usage by
    walking its events."""
    sessions: list[dict] = []
    if not SESSIONS_LOG.exists():
        print("  (no sessions.log; nothing to load)")
        return sessions

    for line in SESSIONS_LOG.read_text().splitlines():
        if not line.strip():
            continue
        ts_str, sess_id, prompt = line.split("\t", 2)
        try:
            events = client.beta.sessions.events.list(session_id=sess_id)
        except Exception as e:
            print(f"  skipping {sess_id}: {e}")
            continue

        in_t = out_t = cc_t = cr_t = 0
        for e in events.data:
            if e.type == "span.model_request_end" and e.model_usage:
                u = e.model_usage
                in_t += u.input_tokens
                out_t += u.output_tokens
                cc_t += u.cache_creation_input_tokens
                cr_t += u.cache_read_input_tokens

        cost = (
            in_t * PRICE_INPUT / 1e6
            + out_t * PRICE_OUTPUT / 1e6
            + cc_t * PRICE_CACHE_CREATE / 1e6
            + cr_t * PRICE_CACHE_READ / 1e6
        )

        sessions.append(
            {
                "id": sess_id,
                "started_at": datetime.fromisoformat(ts_str),
                "prompt": prompt,
                "input_tokens": in_t,
                "output_tokens": out_t,
                "cache_create_tokens": cc_t,
                "cache_read_tokens": cr_t,
                "cost_usd": cost,
            }
        )

    sessions.sort(key=lambda s: s["started_at"])
    return sessions


def load_versions() -> list[dict]:
    """Load every version of every memory in the store, oldest first."""
    versions: list[dict] = []
    memories = client.beta.memory_stores.memories.list(memory_store_id=STORE_ID)
    for m in memories.data:
        if getattr(m, "type", None) != "memory":
            continue
        vs = client.beta.memory_stores.memory_versions.list(
            memory_store_id=STORE_ID,
            memory_id=m.id,
        )
        for v in vs.data:
            actor_type = v.created_by.type
            actor_id = (
                getattr(v.created_by, "session_id", None)
                or getattr(v.created_by, "api_key_id", None)
                or "unknown"
            )
            versions.append(
                {
                    "id": v.id,
                    "memory_id": v.memory_id,
                    "path": v.path,
                    "operation": v.operation,
                    "actor_type": actor_type,
                    "actor_id": actor_id,
                    "created_at": v.created_at,
                    "size": v.content_size_bytes or 0,
                }
            )
    versions.sort(key=lambda v: v["created_at"])
    return versions


# ---------- charts ----------

def chart_memory_growth(versions: list[dict], out: Path) -> None:
    """Total store bytes + memory count over time, computed as the head-size
    sum of every memory that's been written to so far."""
    if not versions:
        return

    times = [v["created_at"] for v in versions]
    head_size: dict[str, int] = {}
    sizes: list[int] = []
    counts: list[int] = []
    for v in versions:
        head_size[v["memory_id"]] = v["size"]
        sizes.append(sum(head_size.values()))
        counts.append(len(head_size))

    fig, ax1 = plt.subplots(figsize=(10, 5))
    ax1.fill_between(times, 0, sizes, alpha=0.25, color="tab:blue")
    ax1.plot(times, sizes, "-o", color="tab:blue", label="Total bytes")
    ax1.set_xlabel("Time")
    ax1.set_ylabel("Total bytes")
    ax1.tick_params(axis="x", rotation=30)
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))

    ax2 = ax1.twinx()
    ax2.plot(times, counts, "-s", color="tab:green", label="Memory count")
    ax2.set_ylabel("Memory count", color="tab:green")
    ax2.tick_params(axis="y", labelcolor="tab:green")

    ax1.set_title("Memory store growth over time")
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    plt.close(fig)


def chart_audit_timeline(versions: list[dict], out: Path) -> None:
    """One marker per memory version. y = path, x = time, color = actor,
    shape = operation."""
    if not versions:
        return

    paths = sorted({v["path"] for v in versions})
    path_y = {p: i for i, p in enumerate(paths)}

    actors = sorted({v["actor_id"] for v in versions})
    palette = plt.cm.tab10.colors  # type: ignore[attr-defined]
    actor_color = {a: palette[i % len(palette)] for i, a in enumerate(actors)}

    op_marker = {"created": "o", "modified": "s", "deleted": "x"}

    fig, ax = plt.subplots(figsize=(10, max(3, 1 + 0.6 * len(paths))))
    for v in versions:
        ax.scatter(
            v["created_at"],
            path_y[v["path"]],
            c=[actor_color[v["actor_id"]]],
            marker=op_marker.get(v["operation"], "o"),
            s=120,
            edgecolors="black",
            linewidths=0.5,
        )

    ax.set_yticks(list(path_y.values()))
    ax.set_yticklabels(list(path_y.keys()))
    ax.set_xlabel("Time")
    ax.set_title("Audit timeline — every version, by actor")
    ax.tick_params(axis="x", rotation=30)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    ax.grid(True, alpha=0.3)

    actor_handles = [
        Line2D([0], [0], marker="o", linestyle="", markerfacecolor=actor_color[a],
               markeredgecolor="black", label=a, markersize=10)
        for a in actors
    ]
    op_handles = [
        Line2D([0], [0], marker=m, linestyle="", color="gray", label=op, markersize=10)
        for op, m in op_marker.items()
    ]
    ax.legend(
        handles=actor_handles + op_handles,
        loc="best",
        fontsize=8,
        title="Actor / Operation",
    )

    fig.tight_layout()
    fig.savefig(out, dpi=120)
    plt.close(fig)


def chart_session_token_spend(sessions: list[dict], out: Path) -> None:
    """Stacked bar of tokens per session, segmented by category."""
    if not sessions:
        return

    labels = [f"S{i+1}\n{s['id'][-8:]}" for i, s in enumerate(sessions)]
    inputs = [s["input_tokens"] for s in sessions]
    outputs = [s["output_tokens"] for s in sessions]
    cc = [s["cache_create_tokens"] for s in sessions]
    cr = [s["cache_read_tokens"] for s in sessions]

    x = list(range(len(sessions)))
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(x, inputs, label="Input (fresh)", color="tab:red")
    base2 = inputs
    ax.bar(x, outputs, bottom=base2, label="Output", color="tab:orange")
    base3 = [a + b for a, b in zip(base2, outputs)]
    ax.bar(x, cc, bottom=base3, label="Cache create (1.25×)", color="tab:purple")
    base4 = [a + b for a, b in zip(base3, cc)]
    ax.bar(x, cr, bottom=base4, label="Cache read (0.1×)", color="tab:green")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7)
    ax.set_ylabel("Tokens")
    ax.set_title("Token spend per session, by category")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    plt.close(fig)


def chart_cumulative_cost(sessions: list[dict], out: Path) -> None:
    """Running total of API spend across sessions, sorted by start time."""
    if not sessions:
        return

    times = [s["started_at"] for s in sessions]
    cumulative: list[float] = []
    total = 0.0
    for s in sessions:
        total += s["cost_usd"]
        cumulative.append(total)

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(times, cumulative, "-o", linewidth=2)
    ax.fill_between(times, 0, cumulative, alpha=0.2)

    for s, c in zip(sessions, cumulative):
        ax.annotate(
            f"${c:.2f}",
            (s["started_at"], c),
            textcoords="offset points",
            xytext=(5, 8),
            fontsize=8,
        )

    ax.set_xlabel("Time")
    ax.set_ylabel("Cumulative cost (USD)")
    ax.set_title(
        f"Cumulative API cost — {len(sessions)} sessions, total ${cumulative[-1]:.2f}"
    )
    ax.tick_params(axis="x", rotation=30)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    plt.close(fig)


def chart_file_evolution(versions: list[dict], out: Path, path: str = "/crdts.md") -> None:
    """For one memory file: size over its versions, with per-version annotations."""
    file_versions = [v for v in versions if v["path"] == path]
    if not file_versions:
        return

    times = [v["created_at"] for v in file_versions]
    sizes = [v["size"] for v in file_versions]

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.step(times, sizes, where="post", linewidth=2)
    ax.scatter(times, sizes, s=80, zorder=3)

    for i, v in enumerate(file_versions):
        label = f"v{i+1} • {v['operation']} • {v['actor_type'].replace('_actor','')}"
        ax.annotate(
            label,
            (v["created_at"], v["size"]),
            textcoords="offset points",
            xytext=(0, 14),
            ha="center",
            fontsize=8,
        )

    ax.set_xlabel("Time")
    ax.set_ylabel(f"Content size (bytes)")
    ax.set_title(f"Evolution of {path} — {len(file_versions)} versions")
    ax.tick_params(axis="x", rotation=30)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    plt.close(fig)


# ---------- entry point ----------

def main() -> None:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Loading sessions...")
    sessions = load_sessions()
    print(f"  {len(sessions)} sessions loaded")

    print("Loading versions...")
    versions = load_versions()
    print(f"  {len(versions)} versions loaded")

    print("\nGenerating charts...")
    chart_memory_growth(versions, CHARTS_DIR / "01-memory-growth.png")
    chart_audit_timeline(versions, CHARTS_DIR / "02-audit-timeline.png")
    chart_session_token_spend(sessions, CHARTS_DIR / "03-session-token-spend.png")
    chart_cumulative_cost(sessions, CHARTS_DIR / "04-cumulative-cost.png")
    chart_file_evolution(versions, CHARTS_DIR / "05-file-evolution.png")

    for f in sorted(CHARTS_DIR.glob("*.png")):
        size_kb = f.stat().st_size / 1024
        print(f"  ✓ {f}  ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
