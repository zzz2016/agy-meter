#!/usr/bin/env python3
"""
AGY Lifecycle Hook Recorder (PreInvocation / PostInvocation / Stop).

Captures millisecond-precision model invocation timing without interfering with
tool permissions or injecting noise into the conversation.
Appends structured JSONL records to ~/.gemini/antigravity/telemetry/throughput.jsonl.
"""

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

TELEMETRY_DIR = Path.home() / ".gemini/antigravity/telemetry"
STATE_DIR = TELEMETRY_DIR / "state"
LOG_FILE = TELEMETRY_DIR / "throughput.jsonl"


def read_planner_responses(transcript_path: str) -> list:
    if not transcript_path or not os.path.exists(transcript_path):
        return []
    out = []
    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if obj.get("type") == "PLANNER_RESPONSE":
                        out.append(obj)
                except Exception:
                    continue
    except Exception:
        pass
    return out


def state_path(cid: str) -> Path:
    safe = "".join(c for c in cid if c.isalnum() or c in "-_") or "unknown"
    return STATE_DIR / f"{safe}.json"


def handle_event(payload: dict):
    event = payload.get("hookEventName", "")
    cid = payload.get("conversationId") or ""
    tpath = payload.get("transcriptPath") or ""
    if not cid:
        return

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    sp = state_path(cid)
    now_ns = time.time_ns()

    if event == "PreInvocation":
        prs = read_planner_responses(tpath)
        last_step_idx = int(prs[-1].get("step_index", -1)) if prs else -1
        state = {
            "conversation_id": cid,
            "t_start_ns": now_ns,
            "invocation_num": payload.get("invocationNum"),
            "last_pr_step_index": last_step_idx,
            "model_hint": payload.get("modelName", ""),
            "transcript_path": tpath,
        }
        tmp = sp.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(sp)
        return

    if event in ("PostInvocation", "Stop"):
        if not sp.exists():
            return
        try:
            state = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            return

        t_start_ns = state.get("t_start_ns")
        if not t_start_ns:
            return

        prs = read_planner_responses(tpath or state.get("transcript_path", ""))
        prev_idx = int(state.get("last_pr_step_index", -1))
        new_prs = [p for p in prs if int(p.get("step_index", -1)) > prev_idx]
        if not new_prs:
            return

        # Latest newly completed planner response
        pr = new_prs[-1]
        step_idx = int(pr.get("step_index", -1))
        if state.get("recorded_step_index") == step_idx:
            return

        wall_ms = round((now_ns - t_start_ns) / 1e6, 1)
        out_tok = int(pr.get("output_tokens") or 0)
        inp_tok = int(pr.get("input_tokens") or 0)
        cache_tok = int(pr.get("cache_read_tokens") or 0)
        has_tools = bool(pr.get("tool_calls"))

        # PostInvocation fires immediately after model invocation per live AGY docs;
        # Stop fires after final non-tool completion. Only record model_duration_ms when clean.
        surface = "CLI" if "antigravity-cli" in (tpath or "") else "App"
        record = {
            "recorded_at": datetime.now().isoformat(timespec="milliseconds"),
            "hook_event": event,
            "surface": surface,
            "conversation_id": cid,
            "step_index": step_idx,
            "model": pr.get("model") or state.get("model_hint") or "unknown",
            "input_tokens": inp_tok,
            "cache_read_tokens": cache_tok,
            "output_tokens": out_tok,
            "has_tool_calls": has_tools,
            "model_duration_ms": wall_ms,
            "e2e_tps": round(out_tok / (wall_ms / 1000.0), 1) if (wall_ms > 50 and out_tok > 0) else None,
        }

        TELEMETRY_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        state["recorded_step_index"] = step_idx
        state["last_pr_step_index"] = step_idx
        tmp = sp.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(sp)


def main():
    try:
        raw = sys.stdin.read()
        if raw.strip():
            handle_event(json.loads(raw))
    except Exception:
        # Never block or fail the agent loop due to telemetry errors
        pass
    sys.stdout.write("{}\n")


if __name__ == "__main__":
    main()
