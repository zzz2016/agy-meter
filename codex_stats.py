#!/usr/bin/env python3
"""
Local Codex Token Throughput Analyzer (Full Corpus: .jsonl + .jsonl.zst).

Scans:
  - ~/.codex/sessions/**/*(.jsonl|.jsonl.zst)
  - ~/.codex/archived_sessions/**/*(.jsonl|.jsonl.zst)

Methodology (avoiding naive tool-execution contamination):
  - Model call start (`t_start`): latest pre-inference boundary timestamp
    (`turn_context`, `item_completed:UserMessage`, `task_started`, or the last
    `function_call_output` / `custom_tool_call_output` / `web_search_call` output
    before the model begins emitting items for this call).
  - Model call end (`t_end`):
    1) Primary (modern rollouts): `token_usage_record` timestamp (`response.completed`),
       which fires at SSE/WebSocket stream completion BEFORE slow tools finish.
    2) Fallback (legacy rollouts without `token_usage_record`): timestamp of the last
       assistant-emitted `response_item` (`message`, `reasoning`, `function_call`,
       `custom_tool_call`) prior to `event_msg:token_count` (or `token_count` itself
       if no tool call occurred).
  - Computes E2E Output Throughput = `output_tokens / (t_end - t_start)` (millisecond
    timestamps), with breakdowns by:
      * Model + Reasoning Effort + Service Tier
      * Warm-Cache (`cached_input_tokens > 0`) vs Cold-Prefill (`cached_input_tokens == 0`)
      * Reasoning Ratio (`reasoning_output_tokens / output_tokens`)
      * Long-output turns (`output_tokens >= 300`, where TTFT dilution is minimal,
        providing a tight lower bound on true Decode TPS)
      * Recent N days vs Full All-Time corpus
  - Cross-validates rollout timestamps against `~/.codex/logs_2.sqlite` (`post sampling token usage`)
    for overlapping thread/turn IDs.
"""

import argparse
import concurrent.futures
import glob
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HOME = Path.home()
CODEX_DIR = HOME / ".codex"


def parse_iso_ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iter_lines(path: str):
    if path.endswith(".zst"):
        proc = subprocess.Popen(
            ["zstd", "-dc", path],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                if raw.strip():
                    yield raw
        finally:
            proc.stdout.close()
            proc.wait()
    else:
        with open(path, "rb") as f:
            for raw in f:
                if raw.strip():
                    yield raw


def analyze_file(path: str) -> dict:
    records = []
    schema_checks = {"checked": 0, "sum_ok": 0, "reason_le_out": 0}
    cur_model = "unknown"
    cur_effort = "default"
    cur_tier = "standard"

    t_start = None
    last_assistant_ts = None
    saw_tool_call_since_usage = False
    has_tur_in_file = False
    prev_total_out = 0
    seen_response_ids = set()

    # Pass 1: parse streaming lines
    try:
        for raw in iter_lines(path):
            try:
                obj = json.loads(raw)
            except Exception:
                continue

            ts_str = obj.get("timestamp")
            ts = None
            if ts_str:
                try:
                    ts = parse_iso_ts(ts_str)
                except Exception:
                    ts = None

            etype = obj.get("type")
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                payload = {}
            ptype = payload.get("type")

            if etype == "turn_context":
                if payload.get("model"):
                    cur_model = str(payload["model"])
                if payload.get("effort"):
                    cur_effort = str(payload["effort"])
                elif isinstance(payload.get("collaboration_mode"), dict):
                    st = (payload["collaboration_mode"].get("settings") or {})
                    if st.get("reasoning_effort"):
                        cur_effort = str(st["reasoning_effort"])
                stier = payload.get("service_tier")
                cur_tier = str(stier) if stier else "standard"
                if ts is not None:
                    t_start = ts
                    last_assistant_ts = None
                    saw_tool_call_since_usage = False
                continue

            if etype == "event_msg" and ptype == "task_started":
                if ts is not None:
                    t_start = ts
                    last_assistant_ts = None
                    saw_tool_call_since_usage = False
                continue

            if etype == "event_msg" and ptype == "item_completed":
                item = payload.get("item") or {}
                itype = item.get("type")
                if itype == "UserMessage" and ts is not None:
                    t_start = ts
                    last_assistant_ts = None
                    saw_tool_call_since_usage = False
                continue

            if etype == "response_item":
                if ptype in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
                    # Tool completed -> next model call can begin after this timestamp
                    if ts is not None:
                        t_start = ts
                        last_assistant_ts = None
                        saw_tool_call_since_usage = False
                elif ptype == "message" and payload.get("role") == "user":
                    if ts is not None:
                        t_start = ts
                        last_assistant_ts = None
                        saw_tool_call_since_usage = False
                elif ptype in ("message", "reasoning", "function_call", "custom_tool_call"):
                    if ptype == "message" and payload.get("role") != "assistant":
                        continue
                    if ts is not None:
                        last_assistant_ts = ts
                    if ptype in ("function_call", "custom_tool_call"):
                        saw_tool_call_since_usage = True
                continue

            if etype == "token_usage_record":
                has_tur_in_file = True
                rid = payload.get("response_id")
                if rid and rid in seen_response_ids:
                    continue
                if rid:
                    seen_response_ids.add(rid)
                usage = payload.get("usage") or {}
                out_tok = int(usage.get("output_tokens") or 0)
                inp_tok = int(usage.get("input_tokens") or 0)
                cached_tok = int(usage.get("cached_input_tokens") or 0)
                reason_tok = int(usage.get("reasoning_output_tokens") or 0)
                tot_tok = int(usage.get("total_tokens") or 0)

                if tot_tok > 0:
                    schema_checks["checked"] += 1
                    if inp_tok + out_tok == tot_tok:
                        schema_checks["sum_ok"] += 1
                    if reason_tok <= out_tok:
                        schema_checks["reason_le_out"] += 1

                if ts is not None and t_start is not None and out_tok >= 20:
                    dt = ts - t_start
                    if 0.2 <= dt <= 600.0:
                        records.append({
                            "ts": ts,
                            "model": cur_model,
                            "effort": cur_effort,
                            "service_tier": cur_tier,
                            "input_tokens": inp_tok,
                            "cached_input_tokens": cached_tok,
                            "output_tokens": out_tok,
                            "reasoning_output_tokens": reason_tok,
                            "duration_s": round(dt, 3),
                            "tps": out_tok / dt,
                            "source": "tur-ms",
                            "thread_id": payload.get("thread_id"),
                            "turn_id": payload.get("turn_id"),
                            "total_thread_tokens": (payload.get("thread_token_usage") or {}).get("total_tokens"),
                        })
                # Advance start baseline in case next call has no intervening tool output
                if ts is not None and not saw_tool_call_since_usage:
                    t_start = ts
                last_assistant_ts = None
                continue

            if etype == "event_msg" and ptype == "token_count" and not has_tur_in_file:
                info = payload.get("info")
                if not isinstance(info, dict):
                    continue
                tot = info.get("total_token_usage") or {}
                last = info.get("last_token_usage") or {}
                cur_total_out = int(tot.get("output_tokens") or 0)
                # Deduplicate repeated token_count snapshots with identical total_output_tokens
                if cur_total_out <= prev_total_out:
                    continue
                prev_total_out = cur_total_out

                out_tok = int(last.get("output_tokens") or 0)
                inp_tok = int(last.get("input_tokens") or 0)
                cached_tok = int(last.get("cached_input_tokens") or 0)
                reason_tok = int(last.get("reasoning_output_tokens") or 0)
                tot_tok = int(last.get("total_tokens") or 0)

                if tot_tok > 0:
                    schema_checks["checked"] += 1
                    if inp_tok + out_tok == tot_tok:
                        schema_checks["sum_ok"] += 1
                    if reason_tok <= out_tok:
                        schema_checks["reason_le_out"] += 1

                # For legacy files, use last_assistant_ts if available (avoids tool execution time!)
                t_end = last_assistant_ts if (last_assistant_ts and t_start and last_assistant_ts > t_start) else ts
                if t_end is not None and t_start is not None and out_tok >= 20:
                    dt = t_end - t_start
                    if 0.2 <= dt <= 600.0:
                        records.append({
                            "ts": t_end,
                            "model": cur_model,
                            "effort": cur_effort,
                            "service_tier": cur_tier,
                            "input_tokens": inp_tok,
                            "cached_input_tokens": cached_tok,
                            "output_tokens": out_tok,
                            "reasoning_output_tokens": reason_tok,
                            "duration_s": round(dt, 3),
                            "tps": out_tok / dt,
                            "source": "legacy-ms",
                            "thread_id": None,
                            "turn_id": None,
                            "total_thread_tokens": None,
                        })
                if ts is not None and not saw_tool_call_since_usage:
                    t_start = ts
                last_assistant_ts = None
    except Exception:
        pass

    return {"records": records, "schema_checks": schema_checks}


def cross_validate_sqlite(records: list) -> dict:
    """Independently cross-check rollout token_usage_record timestamps against logs_2.sqlite."""
    dbp = CODEX_DIR / "logs_2.sqlite"
    if not dbp.exists():
        return {"available": False}

    # Index recent tur-ms records by (thread_id, turn_id)
    by_turn = defaultdict(list)
    for r in records:
        if r.get("source") == "tur-ms" and r.get("thread_id") and r.get("turn_id"):
            by_turn[(r["thread_id"], r["turn_id"])].append(r)

    con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
    cur = con.cursor()
    rows = cur.execute(
        "SELECT ts, ts_nanos, thread_id, feedback_log_body FROM logs "
        "WHERE target = 'codex_core::session::turn' AND feedback_log_body LIKE '%post sampling token usage%' "
        "ORDER BY id DESC LIMIT 1000"
    ).fetchall()
    con.close()

    turn_re = re.compile(r"turn_id=([0-9a-f-]+)")
    diffs_ms = []
    matched_turns = 0
    for ts_s, ts_ns, tid, body in rows:
        m = turn_re.search(body or "")
        if not m:
            continue
        turn_id = m.group(1)
        cands = by_turn.get((tid, turn_id))
        if not cands:
            continue
        log_t = ts_s + ts_ns / 1e9
        best_diff = min(abs(log_t - c["ts"]) for c in cands)
        if best_diff < 5.0:
            diffs_ms.append(best_diff * 1000.0)
            matched_turns += 1

    return {
        "available": True,
        "sqlite_rows_checked": len(rows),
        "matched_invocations": matched_turns,
        "median_abs_diff_ms": round(statistics.median(diffs_ms), 1) if diffs_ms else None,
        "p90_abs_diff_ms": round(sorted(diffs_ms)[int(len(diffs_ms) * 0.9)], 1) if diffs_ms else None,
    }


def summarize(records: list, group_by_effort: bool = False, min_n: int = 10):
    groups = defaultdict(list)
    for r in records:
        if group_by_effort:
            key = f"{r['model']} ({r['effort']})" + (f" [{r['service_tier']}]" if r["service_tier"] != "standard" else "")
        else:
            key = r["model"] + (f" [{r['service_tier']}]" if r["service_tier"] != "standard" else "")
        groups[key].append(r)

    out = []
    for k, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < min_n:
            continue
        all_tps = sorted(r["tps"] for r in rows)
        warm = sorted(r["tps"] for r in rows if r["cached_input_tokens"] > 0)
        cold = sorted(r["tps"] for r in rows if r["cached_input_tokens"] == 0)
        long_out = sorted(r["tps"] for r in rows if r["output_tokens"] >= 300)
        total_out_sum = sum(r["output_tokens"] for r in rows)
        total_dt_sum = sum(r["duration_s"] for r in rows)
        total_reason_sum = sum(r["reasoning_output_tokens"] for r in rows)
        cache_ratios = [
            r["cached_input_tokens"] / r["input_tokens"] * 100.0
            for r in rows
            if r["input_tokens"] > 0
        ]
        out.append({
            "key": k,
            "n": len(rows),
            "p50": round(statistics.median(all_tps), 1),
            "p90": round(all_tps[min(len(all_tps) - 1, int(len(all_tps) * 0.9))], 1),
            "weighted_tps": round(total_out_sum / total_dt_sum, 1) if total_dt_sum > 0 else 0.0,
            "warm_p50": round(statistics.median(warm), 1) if len(warm) >= 3 else None,
            "cold_p50": round(statistics.median(cold), 1) if len(cold) >= 3 else None,
            "long_out_p50": round(statistics.median(long_out), 1) if len(long_out) >= 5 else None,
            "long_n": len(long_out),
            "med_out": int(statistics.median(r["output_tokens"] for r in rows)),
            "med_dt": round(statistics.median(r["duration_s"] for r in rows), 1),
            "reason_pct": round(total_reason_sum / total_out_sum * 100.0, 1) if total_out_sum > 0 else 0.0,
            "cache_pct": round(statistics.mean(cache_ratios), 1) if cache_ratios else 0.0,
            "total_out_m": round(total_out_sum / 1e6, 2),
        })
    return out


def decompose_ttft_decode(records: list, min_n: int = 50):
    """Separate effective TTFT (intercept) and true steady-state Decode TPS (1/slope) via bin-median linear regression on warm-cache calls."""
    by_model = defaultdict(list)
    for r in records:
        by_model[r["model"]].append(r)

    bins = [(50, 150), (150, 300), (300, 600), (600, 1200), (1200, 2500), (2500, 6000)]
    results = []
    for m, rows in sorted(by_model.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < min_n:
            continue
        warm = [r for r in rows if r["cached_input_tokens"] > 0 and r["duration_s"] < 180]

        def med_bucket(lo, hi):
            vals = [r["tps"] for r in warm if lo <= r["output_tokens"] < hi]
            return round(statistics.median(vals), 1) if len(vals) >= 10 else None

        xs, ys = [], []
        for lo, hi in bins:
            sub = [r for r in warm if lo <= r["output_tokens"] < hi]
            if len(sub) >= 15:
                xs.append(statistics.median(r["output_tokens"] for r in sub))
                ys.append(statistics.median(r["duration_s"] for r in sub))

        est_ttft, est_decode, r2 = None, None, None
        if len(xs) >= 3:
            mx, my = statistics.mean(xs), statistics.mean(ys)
            sxx = sum((x - mx) ** 2 for x in xs)
            sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            slope = sxy / sxx if sxx > 0 else 0
            intercept = my - slope * mx
            if slope > 0:
                est_decode = round(1.0 / slope, 1)
                est_ttft = round(intercept, 2)
                ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
                ss_tot = sum((y - my) ** 2 for y in ys)
                r2 = round(1.0 - ss_res / ss_tot, 4) if ss_tot > 0 else 0.0

        results.append({
            "model": m,
            "n": len(rows),
            "tps_20_150": med_bucket(20, 150),
            "tps_150_500": med_bucket(150, 500),
            "tps_500_1500": med_bucket(500, 1500),
            "tps_1500_plus": med_bucket(1500, 100000),
            "est_ttft_s": est_ttft,
            "est_decode_tps": est_decode,
            "r2": r2,
        })
    return results


def print_decomposition(rows: list):
    print("\n=== TTFT vs True Steady-State Decode TPS Decomposition (Warm Cache, Recent Window) ===")
    print(
        f"{'Model':<18} {'N':>6} {'20-150t':>8} {'150-500t':>9} {'500-1.5k':>9} {'1.5k+':>8} "
        f"{'Est TTFT':>9} {'True Decode':>12} {'Fit R^2':>9}"
    )
    print("-" * 96)
    for r in rows:
        def fmt(v): return f"{v:6.1f}" if v is not None else "     -"
        ttft = f"{r['est_ttft_s']:7.2f}s" if r["est_ttft_s"] is not None else "       -"
        dec = f"{r['est_decode_tps']:7.1f} t/s" if r["est_decode_tps"] is not None else "           -"
        r2 = f"{r['r2']:8.4f}" if r["r2"] is not None else "        -"
        print(
            f"{r['model']:<18} {r['n']:>6} {fmt(r['tps_20_150']):>8} {fmt(r['tps_150_500']):>9} "
            f"{fmt(r['tps_500_1500']):>9} {fmt(r['tps_1500_plus']):>8} {ttft:>9} {dec:>12} {r2:>9}"
        )


def print_table(title: str, rows: list):
    print(f"\n=== {title} ===")
    print(
        f"{'Model':<32} {'N':>6} {'P50':>6} {'LongP50':>8} {'WgtTPS':>7} {'Warm':>6} {'Cold':>6} "
        f"{'P90':>6} {'MedOut':>6} {'Reas%':>6} {'Cache%':>7} {'Out(M)':>7}"
    )
    print("-" * 114)
    for r in rows:
        w = f"{r['warm_p50']:.1f}" if r["warm_p50"] is not None else "-"
        c = f"{r['cold_p50']:.1f}" if r["cold_p50"] is not None else "-"
        lp = f"{r['long_out_p50']:.1f}" if r["long_out_p50"] is not None else "-"
        print(
            f"{r['key']:<32} {r['n']:>6} {r['p50']:>6.1f} {lp:>8} {r['weighted_tps']:>7.1f} "
            f"{w:>6} {c:>6} {r['p90']:>6.1f} {r['med_out']:>6} {r['reason_pct']:>5.1f}% "
            f"{r['cache_pct']:>6.1f}% {r['total_out_m']:>6.2f}M"
        )


def main():
    ap = argparse.ArgumentParser(description="Full-corpus local Codex token throughput statistics.")
    ap.add_argument("--days", type=int, default=30, help="Recent window in days (default 30)")
    ap.add_argument("--json", action="store_true", help="Output JSON")
    ap.add_argument("--by-effort", action="store_true", help="Break down by reasoning effort")
    args = ap.parse_args()

    t0 = time.perf_counter()
    files = []
    for sub in ("sessions", "archived_sessions"):
        root = CODEX_DIR / sub
        if not root.exists():
            continue
        files.extend(glob.glob(str(root / "**" / "*.jsonl"), recursive=True))
        files.extend(glob.glob(str(root / "**" / "*.jsonl.zst"), recursive=True))
    files = sorted(set(files))

    all_records = []
    schema_tot = {"checked": 0, "sum_ok": 0, "reason_le_out": 0}
    with concurrent.futures.ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as ex:
        for res in ex.map(analyze_file, files, chunksize=16):
            all_records.extend(res["records"])
            for k in schema_tot:
                schema_tot[k] += res["schema_checks"][k]

    all_records.sort(key=lambda r: r["ts"])
    now = time.time()
    recent_cutoff = now - args.days * 86400
    recent_records = [r for r in all_records if r["ts"] >= recent_cutoff]

    sqlite_xcheck = cross_validate_sqlite(all_records)
    elapsed = time.perf_counter() - t0

    by_source = defaultdict(int)
    for r in all_records:
        by_source[r["source"]] += 1

    report = {
        "scanned_files": len(files),
        "scan_seconds": round(elapsed, 2),
        "total_calls": len(all_records),
        "recent_days": args.days,
        "recent_calls": len(recent_records),
        "date_range": (
            [
                datetime.fromtimestamp(all_records[0]["ts"]).strftime("%Y-%m-%d"),
                datetime.fromtimestamp(all_records[-1]["ts"]).strftime("%Y-%m-%d"),
            ]
            if all_records
            else []
        ),
        "source_breakdown": dict(by_source),
        "schema_invariants": schema_tot,
        "sqlite_cross_validation": sqlite_xcheck,
        "recent_by_model": summarize(recent_records, group_by_effort=False, min_n=5),
        "recent_decomposition": decompose_ttft_decode(recent_records, min_n=50),
        "recent_by_model_effort": summarize(recent_records, group_by_effort=True, min_n=10),
        "all_time_by_model": summarize(all_records, group_by_effort=False, min_n=20),
    }

    if args.json:
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    print(
        f"Codex Corpus Scan: {report['scanned_files']} files in {report['scan_seconds']}s | "
        f"{report['total_calls']:,} model calls ({report['date_range'][0]} -> {report['date_range'][1]}) | "
        f"sources={report['source_breakdown']}"
    )
    print(
        f"Schema Invariants: input+output==total: {schema_tot['sum_ok']}/{schema_tot['checked']} "
        f"({schema_tot['sum_ok']/max(1,schema_tot['checked'])*100:.2f}%), "
        f"reasoning<=output: {schema_tot['reason_le_out']}/{schema_tot['checked']} "
        f"({schema_tot['reason_le_out']/max(1,schema_tot['checked'])*100:.2f}%)"
    )
    print(f"SQLite Cross-Validation (logs_2.sqlite): {sqlite_xcheck}")
    print_table(f"Recent {args.days} Days — By Model (LongP50 = output>=300 tok, tight decode lower bound)", report["recent_by_model"])
    print_decomposition(report["recent_decomposition"])
    print_table(f"Recent {args.days} Days — By Model × Effort × Service Tier", report["recent_by_model_effort"])
    print_table("All-Time Corpus — By Model", report["all_time_by_model"])


if __name__ == "__main__":
    main()
