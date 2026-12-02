#!/usr/bin/env python3
"""
AGY Token Throughput Analyzer (App + CLI + Hook Telemetry).

Reads raw Antigravity transcripts from:
  - ~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl (Antigravity App)
  - ~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl (Antigravity CLI)
  - ~/.gemini/antigravity/telemetry/throughput.jsonl (Optional millisecond hook telemetry)
  - ~/.gemini/antigravity/telemetry/benchmarks.jsonl (Calibrated stream-json decode benchmarks)

Explicitly separates:
  1. Warm-cache vs Cold-prefill E2E throughput (prefill drag isolation)
  2. Hook-measured (ms precision, includes final non-tool turns) vs Transcript-derived (1s quantized, tool-call turns)
  3. True calibrated Decode TPS (from stream-json benchmarks, separating thinking_tokens & TTFT)
"""

import argparse
import glob
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SOURCES = [
    ("App", HOME / ".gemini/antigravity/brain"),
    ("CLI", HOME / ".gemini/antigravity-cli/brain"),
]
TELEMETRY_DIR = HOME / ".gemini/antigravity/telemetry"
HOOK_LOG = TELEMETRY_DIR / "throughput.jsonl"
BENCH_LOG = TELEMETRY_DIR / "benchmarks.jsonl"


def parse_iso_ts(ts_str: str) -> float:
    return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()


def short_model(model: str) -> str:
    if not model:
        return "unknown"
    m = model.lower()
    replacements = [
        ("gemini-4-neon-", "Neon-"),
        ("gemini-4-carbon-", "Carbon-"),
        ("gemini-4-argon-", "Argon-"),
        ("gemini-4-hydrogen-tiered-", "H2T-"),
        ("gemini-4-hydrogen-", "H2-"),
        ("gemini-3.8-flash-", "G3.8F-"),
        ("claude-opus-5-5-", "Opus5.5-"),
        ("claude-sonnet-5-5-", "Sonnet5.5-"),
        ("gemini-pro-orchestrator-", "Orch-"),
    ]
    for prefix, short in replacements:
        if m.startswith(prefix):
            suffix = m[len(prefix):]
            abbr = {"xhigh": "XH", "high": "H", "medium": "M", "low": "L"}.get(suffix, suffix)
            return f"{short}{abbr}"
    return model[:18]


def load_hook_records() -> dict:
    """Index millisecond-accurate hook records by (conversation_id, step_index)."""
    records = {}
    if not HOOK_LOG.exists():
        return records
    try:
        with HOOK_LOG.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    cid = obj.get("conversation_id")
                    sidx = obj.get("step_index")
                    if cid is not None and sidx is not None:
                        records[(cid, int(sidx))] = obj
                except Exception:
                    continue
    except Exception:
        pass
    return records


def load_latest_benchmarks() -> list:
    if not BENCH_LOG.exists():
        return []
    out = []
    try:
        with BENCH_LOG.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        pass
    return out[-10:]


def scan_transcripts(max_files_per_source: int = 80, min_output_tokens: int = 50):
    hook_map = load_hook_records()
    now = time.time()
    turns = []
    active_session = None

    for surface, brain_dir in SOURCES:
        if not brain_dir.exists():
            continue
        pattern = str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")
        files = glob.glob(pattern)
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        files = files[:max_files_per_source]

        for fp in files:
            try:
                mtime = os.path.getmtime(fp)
            except OSError:
                continue
            cid = Path(fp).parents[2].name
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    steps = [json.loads(l) for l in f if l.strip()]
            except Exception:
                continue
            if not steps:
                continue

            # Detect active generation: transcript modified recently & last step is USER_INPUT or tool result
            last_step = steps[-1]
            age_s = now - mtime
            if age_s < 20.0:
                last_type = last_step.get("type")
                last_pr = next((s for s in reversed(steps) if s.get("type") == "PLANNER_RESPONSE"), None)
                if last_type in ("USER_INPUT", "GENERIC"):
                    cand = {
                        "surface": surface,
                        "conversation_id": cid,
                        "model": (last_pr or {}).get("model", "unknown"),
                        "model_short": short_model((last_pr or {}).get("model", "unknown")),
                        "elapsed_s": round(max(0.0, age_s), 1),
                        "mtime": mtime,
                    }
                    if active_session is None or mtime > active_session["mtime"]:
                        active_session = cand

            for i, s in enumerate(steps):
                if s.get("type") != "PLANNER_RESPONSE":
                    continue
                out_tok = int(s.get("output_tokens") or 0)
                if out_tok < min_output_tokens:
                    continue
                inp_tok = int(s.get("input_tokens") or 0)
                cache_tok = int(s.get("cache_read_tokens") or 0)
                model = s.get("model") or "unknown"
                step_idx = int(s.get("step_index", i))
                created_at = s.get("created_at")
                if not created_at:
                    continue
                try:
                    t0 = parse_iso_ts(created_at)
                except Exception:
                    continue

                dt = None
                precision = None

                # Prefer millisecond hook measurement for final turns (no tool contamination)
                hk = hook_map.get((cid, step_idx))
                if hk and hk.get("model_duration_ms") and hk["model_duration_ms"] >= 200:
                    dt = hk["model_duration_ms"] / 1000.0
                    precision = "hook-ms"
                elif i + 1 < len(steps) and steps[i + 1].get("type") == "GENERIC" and steps[i + 1].get("source") == "MODEL":
                    nxt_ts = steps[i + 1].get("created_at")
                    if nxt_ts:
                        try:
                            d = parse_iso_ts(nxt_ts) - t0
                            if 1.0 <= d <= 300.0:
                                dt = d
                                precision = "log-1s"
                        except Exception:
                            pass
                elif i == len(steps) - 1 and not s.get("tool_calls"):
                    # Final non-tool response: estimate from file mtime if close to created_at
                    d = mtime - t0
                    if 1.0 <= d <= 300.0:
                        dt = d
                        precision = "mtime-est"

                if dt is None or dt <= 0:
                    continue

                total_in = inp_tok + cache_tok
                cache_hit_pct = (cache_tok / total_in * 100.0) if total_in > 0 else 0.0
                tps = out_tok / dt
                turns.append({
                    "surface": surface,
                    "conversation_id": cid,
                    "step_index": step_idx,
                    "timestamp": t0,
                    "created_at": created_at,
                    "model": model,
                    "model_short": short_model(model),
                    "output_tokens": out_tok,
                    "input_tokens": inp_tok,
                    "cache_read_tokens": cache_tok,
                    "cache_hit_pct": round(cache_hit_pct, 1),
                    "warm_cache": cache_tok > 0,
                    "duration_s": round(dt, 2),
                    "e2e_tps": round(tps, 1),
                    "precision": precision,
                    "has_tools": bool(s.get("tool_calls")),
                })

    turns.sort(key=lambda x: x["timestamp"], reverse=True)
    return turns, active_session


def summarize_models(turns: list):
    by_model = defaultdict(list)
    for t in turns:
        by_model[t["model"]].append(t)

    summary = []
    for model, rows in sorted(by_model.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < 3:
            continue
        all_tps = sorted(r["e2e_tps"] for r in rows)
        warm_tps = sorted(r["e2e_tps"] for r in rows if r["warm_cache"])
        cold_tps = sorted(r["e2e_tps"] for r in rows if not r["warm_cache"])
        summary.append({
            "model": model,
            "model_short": short_model(model),
            "n": len(rows),
            "p50_tps": round(statistics.median(all_tps), 1),
            "p90_tps": round(all_tps[min(len(all_tps) - 1, int(len(all_tps) * 0.9))], 1),
            "mean_tps": round(statistics.mean(all_tps), 1),
            "warm_p50_tps": round(statistics.median(warm_tps), 1) if warm_tps else None,
            "cold_p50_tps": round(statistics.median(cold_tps), 1) if cold_tps else None,
            "med_output_tokens": int(statistics.median(r["output_tokens"] for r in rows)),
            "med_duration_s": round(statistics.median(r["duration_s"] for r in rows), 1),
            "avg_cache_hit_pct": round(statistics.mean(r["cache_hit_pct"] for r in rows), 1),
        })
    return summary


def build_report(max_files: int = 80, recent_n: int = 8):
    turns, active = scan_transcripts(max_files_per_source=max_files)
    models = summarize_models(turns)
    benchmarks = load_latest_benchmarks()
    latest = turns[0] if turns else None

    # Rolling average of last 5 turns for the latest model
    rolling_tps = None
    if latest:
        same_model = [t["e2e_tps"] for t in turns[:15] if t["model"] == latest["model"]][:5]
        if same_model:
            rolling_tps = round(statistics.median(same_model), 1)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total_measured_turns": len(turns),
        "active_session": active,
        "latest_turn": latest,
        "latest_rolling_p50_tps": rolling_tps,
        "recent_turns": turns[:recent_n],
        "model_summary": models,
        "calibrated_benchmarks": benchmarks,
    }


def print_table(report: dict):
    print(f"AGY Throughput Telemetry ({report['generated_at']}) — {report['total_measured_turns']} measured turns")
    if report["latest_turn"]:
        lt = report["latest_turn"]
        print(
            f"Latest: [{lt['surface']}] {lt['model']} | {lt['e2e_tps']:.1f} tok/s (E2E, {lt['precision']}) | "
            f"out={lt['output_tokens']} tok in {lt['duration_s']}s | cache={lt['cache_hit_pct']}% | "
            f"rolling P50={report['latest_rolling_p50_tps']} tok/s"
        )
    print()
    print(f"{'Model':<30} {'N':>5} {'P50':>7} {'WarmP50':>8} {'ColdP50':>8} {'P90':>7} {'MedOut':>7} {'Cache%':>7}")
    print("-" * 86)
    for m in report["model_summary"]:
        w = f"{m['warm_p50_tps']:.1f}" if m["warm_p50_tps"] is not None else "-"
        c = f"{m['cold_p50_tps']:.1f}" if m["cold_p50_tps"] is not None else "-"
        print(
            f"{m['model']:<30} {m['n']:>5} {m['p50_tps']:>7.1f} {w:>8} {c:>8} "
            f"{m['p90_tps']:>7.1f} {m['med_output_tokens']:>7} {m['avg_cache_hit_pct']:>6.1f}%"
        )

    if report["calibrated_benchmarks"]:
        print("\nCalibrated True-Decode Benchmarks (agy --output-format stream-json):")
        print(f"{'Model':<26} {'VisDecode':>10} {'E2E':>8} {'TTFT(vis)':>10} {'OutTok':>7} {'ThinkTok':>9} {'VisTok':>7}")
        print("-" * 84)
        for b in report["calibrated_benchmarks"][-6:]:
            print(
                f"{b['model']:<26} {b['visible_decode_tps']:>10.1f} {b['e2e_tps']:>8.1f} "
                f"{b['ttft_visible_s']:>9.2f}s {b['output_tokens']:>7} {b['thinking_tokens']:>9} {b['visible_tokens']:>7}"
            )


def main():
    ap = argparse.ArgumentParser(description="Analyze AGY model token throughput from local transcripts & hooks.")
    ap.add_argument("--json", action="store_true", help="Emit JSON report")
    ap.add_argument("--max-files", type=int, default=80, help="Max recent transcripts per surface")
    ap.add_argument("--recent", type=int, default=8, help="Number of recent turns to include")
    args = ap.parse_args()

    report = build_report(max_files=args.max_files, recent_n=args.recent)
    if args.json:
        json.dump(report, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    else:
        print_table(report)


if __name__ == "__main__":
    main()
