#!/usr/bin/env python3
"""
Antigravity CLI (`agy`) Custom Status Line Script.

Reads the official Antigravity CLI statusLine JSON payload from stdin and renders
a compact ANSI-colored throughput & token telemetry bar.

Measures live per-turn E2E throughput directly from `agent_state` transitions
(`working` -> `tool_use`/`idle`) paired with `context_window.total_output_tokens`
deltas, with fallback to transcript_path / hook telemetry.
"""

import json
import os
import sys
import time
from pathlib import Path

STATE_FILE = Path.home() / ".gemini/antigravity/telemetry/cli_statusline_state.json"
QUOTA_FILE = Path.home() / ".gemini/antigravity/telemetry/agy_quota.json"
QUOTA_HISTORY_FILE = Path.home() / ".gemini/antigravity/telemetry/quota_history.jsonl"


def save_quota_snapshot(data: dict, now: float):
    quota = data.get("quota")
    if not isinstance(quota, dict) or not quota:
        return
    try:
        QUOTA_FILE.parent.mkdir(parents=True, exist_ok=True)
        prev_quota = None
        if QUOTA_FILE.exists():
            try:
                prev_quota = json.loads(QUOTA_FILE.read_text(encoding="utf-8")).get("quota")
            except Exception:
                prev_quota = None
        payload = {
            "updated_at": now,
            "plan_tier": data.get("plan_tier"),
            "quota": quota,
        }
        tmp = QUOTA_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(QUOTA_FILE)

        # Append to append-only audit ledger whenever any bucket's remaining_fraction or reset_time changes
        def fingerprint(q):
            if not isinstance(q, dict):
                return None
            return {
                k: (round(float(v.get("remaining_fraction", -1)), 6), v.get("reset_time"))
                for k, v in sorted(q.items())
                if isinstance(v, dict)
            }

        if fingerprint(quota) != fingerprint(prev_quota):
            with QUOTA_HISTORY_FILE.open("a", encoding="utf-8") as hf:
                hf.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass

# ANSI helpers
RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
RED = "\033[31m"


def short_model(model_obj) -> str:
    if not isinstance(model_obj, dict):
        return "no-model"
    raw = model_obj.get("display_name") or model_obj.get("id") or "unknown"
    return (
        raw.replace("Gemini 4 ", "G4 ")
        .replace("Claude ", "")
        .replace(" (High)", "·H")
        .replace(" (XHigh)", "·XH")
        .replace(" (Medium)", "·M")
        .replace(" (Low)", "·L")
    )


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict):
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(STATE_FILE)
    except Exception:
        pass


def fmt_k(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def tps_color(tps: float) -> str:
    if tps >= 100:
        return GREEN
    if tps >= 50:
        return CYAN
    if tps >= 25:
        return YELLOW
    return RED


def main():
    raw = sys.stdin.read().strip()
    if not raw:
        return
    try:
        data = json.loads(raw)
    except Exception:
        return

    now = time.time()
    save_quota_snapshot(data, now)
    cid = data.get("conversation_id") or data.get("session_id") or "default"
    agent_state = data.get("agent_state") or "idle"
    cw = data.get("context_window") or {}
    total_out = int(cw.get("total_output_tokens") or 0)
    used_pct = cw.get("used_percentage")
    cur = cw.get("current_usage") or {}
    cur_in = int(cur.get("input_tokens") or 0)
    cur_cache = int(cur.get("cache_read_input_tokens") or 0)
    cache_pct = (cur_cache / (cur_in + cur_cache) * 100.0) if (cur_in + cur_cache) > 0 else None

    all_state = load_state()
    st = all_state.get(cid) or {
        "last_state": "idle",
        "work_start_t": None,
        "work_start_out": total_out,
        "last_out": total_out,
        "last_tps": None,
        "last_turn_out": 0,
        "last_turn_dt": 0.0,
        "total_gen_s": 0.0,
        "total_gen_out": 0,
    }

    prev_state = st.get("last_state", "idle")

    # Entering working state -> mark invocation start
    if agent_state == "working" and prev_state != "working":
        st["work_start_t"] = now
        st["work_start_out"] = total_out

    # Output tokens jumped while working or on exit from working -> compute turn throughput
    if total_out > st.get("last_out", 0):
        delta_out = total_out - st.get("work_start_out", st.get("last_out", 0))
        t0 = st.get("work_start_t")
        if t0 and (now - t0) >= 0.25 and delta_out > 0:
            dt = now - t0
            st["last_tps"] = round(delta_out / dt, 1)
            st["last_turn_out"] = delta_out
            st["last_turn_dt"] = round(dt, 1)
            # Only accumulate finalized turns once leaving working
            if agent_state != "working":
                st["total_gen_s"] = round(st.get("total_gen_s", 0.0) + dt, 2)
                st["total_gen_out"] = int(st.get("total_gen_out", 0)) + delta_out
                st["work_start_t"] = None
                st["work_start_out"] = total_out
        st["last_out"] = total_out
    elif agent_state != "working" and prev_state == "working":
        # Finished working without token jump yet; keep work_start_t briefly in case usage lands next tick
        if st.get("work_start_t") and (now - st["work_start_t"]) > 10.0:
            st["work_start_t"] = None

    st["last_state"] = agent_state
    st["updated_at"] = now
    # Keep state file tiny (last 20 conversations)
    all_state[cid] = st
    if len(all_state) > 20:
        oldest = sorted(all_state.items(), key=lambda kv: kv[1].get("updated_at", 0))[:-20]
        for k, _ in oldest:
            all_state.pop(k, None)
    save_state(all_state)

    parts = []
    # 1. Throughput pill
    if agent_state == "working" and st.get("work_start_t"):
        elapsed = max(0.0, now - st["work_start_t"])
        if st.get("last_tps"):
            parts.append(f"{YELLOW}● GEN {elapsed:.1f}s{RESET} {DIM}(prev {st['last_tps']:.1f} t/s){RESET}")
        else:
            parts.append(f"{YELLOW}● GEN {elapsed:.1f}s{RESET}")
    elif st.get("last_tps"):
        c = tps_color(st["last_tps"])
        avg_str = ""
        if st.get("total_gen_s", 0) > 1.0 and st.get("total_gen_out", 0) > 0:
            avg_tps = st["total_gen_out"] / st["total_gen_s"]
            avg_str = f" {DIM}avg {avg_tps:.0f}{RESET}"
        parts.append(f"{c}{BOLD}⚡ {st['last_tps']:.1f} tok/s{RESET}{avg_str}")
    else:
        parts.append(f"{DIM}⚡ -- tok/s{RESET}")

    # 2. Model
    parts.append(f"{MAGENTA}{short_model(data.get('model'))}{RESET}")

    # 3. Output + Cache + Context
    tok_bits = [f"out:{fmt_k(total_out)}"]
    if cache_pct is not None:
        tok_bits.append(f"cache:{cache_pct:.0f}%")
    if used_pct is not None:
        tok_bits.append(f"ctx:{used_pct:.0f}%")
    parts.append(f"{DIM}{' · '.join(tok_bits)}{RESET}")

    # 4. Cost (if reported)
    cost = data.get("cost")
    if isinstance(cost, dict) and cost.get("total_usd") is not None:
        parts.append(f"{DIM}${cost['total_usd']:.3f}{RESET}")

    sys.stdout.write("  │  ".join(parts) + "\n")


if __name__ == "__main__":
    main()
