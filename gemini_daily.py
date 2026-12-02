#!/usr/bin/env python3
"""
Daily Gemini Token Consumption Analyzer (Local Timezone).

Reads all local AGY App & CLI trajectories:
  - ~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl
  - ~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl

Accounting invariants verified on local corpus:
  - `input_tokens` and `cache_read_tokens` are DISJOINT in AGY transcripts:
      total_prompt = input_tokens (uncached/fresh) + cache_read_tokens (cached)
      total_tokens = input_tokens + cache_read_tokens + output_tokens
  - `output_tokens` includes hidden thinking tokens.
  - Buckets by LOCAL calendar date (machine timezone, e.g. Asia/Shanghai UTC+8).
  - Strictly separates:
      * Gemini models (`gemini-*`)
      * Unlabeled pre-2026-11-18 AGY turns (before `model` key was added to transcript schema)
      * 3P models (`claude-*`, `gpt-*`, placeholders)
"""

import argparse
import glob
import json
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SOURCES = [
    ("App", HOME / ".gemini/antigravity/brain"),
    ("CLI", HOME / ".gemini/antigravity-cli/brain"),
]


def classify_model(model: str) -> str:
    m = (model or "").lower().strip()
    if not m or m == "unknown":
        return "unlabeled"
    if m.startswith("gemini"):
        return "gemini"
    if m.startswith("claude") or m.startswith("gpt"):
        return "3p"
    return "other"


def model_family(model: str) -> str:
    m = (model or "").lower()
    if m.startswith("gemini-4-neon"):
        return "Neon"
    if m.startswith("gemini-4-carbon"):
        return "Carbon"
    if m.startswith("gemini-4-hydrogen"):
        return "Hydrogen"
    if m.startswith("gemini-4-argon"):
        return "Argon"
    if m.startswith("gemini-3.8"):
        return "G3.8"
    if m.startswith("gemini-"):
        return "Other-G"
    return m or "unlabeled"


def fmt_tok(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def collect(include_unlabeled: bool = False):
    seen_step = set()
    by_day = defaultdict(lambda: {
        "turns": 0, "convs": set(),
        "uncached_in": 0, "cache_read": 0, "output": 0,
        "app_out": 0, "cli_out": 0,
        "families": defaultdict(int),
    })
    by_category = defaultdict(lambda: {"turns": 0, "uncached_in": 0, "cache_read": 0, "output": 0})
    by_model = defaultdict(lambda: {"turns": 0, "uncached_in": 0, "cache_read": 0, "output": 0})
    unlabeled_by_day = defaultdict(lambda: {"turns": 0, "uncached_in": 0, "cache_read": 0, "output": 0})

    files_scanned = 0
    for surface, brain_dir in SOURCES:
        if not brain_dir.exists():
            continue
        for fp in glob.glob(str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")):
            files_scanned += 1
            cid = Path(fp).parents[2].name
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    for line in f:
                        if '"PLANNER_RESPONSE"' not in line:
                            continue
                        try:
                            o = json.loads(line)
                        except Exception:
                            continue
                        if o.get("type") != "PLANNER_RESPONSE":
                            continue
                        sidx = o.get("step_index")
                        ts_s = o.get("created_at")
                        if not ts_s:
                            continue
                        inp = int(o.get("input_tokens") or 0)
                        cr = int(o.get("cache_read_tokens") or 0)
                        out = int(o.get("output_tokens") or 0)
                        dedup_key = (cid, sidx, ts_s, out)
                        if dedup_key in seen_step:
                            continue
                        seen_step.add(dedup_key)

                        dt = datetime.fromisoformat(ts_s.replace("Z", "+00:00")).astimezone()
                        day = dt.strftime("%Y-%m-%d")

                        model = o.get("model") or ""
                        cat = classify_model(model)

                        c = by_category[cat]
                        c["turns"] += 1
                        c["uncached_in"] += inp
                        c["cache_read"] += cr
                        c["output"] += out

                        if cat == "unlabeled":
                            u = unlabeled_by_day[day]
                            u["turns"] += 1
                            u["uncached_in"] += inp
                            u["cache_read"] += cr
                            u["output"] += out

                        if cat == "gemini" or (include_unlabeled and cat == "unlabeled"):
                            d = by_day[day]
                            d["turns"] += 1
                            d["convs"].add(cid)
                            d["uncached_in"] += inp
                            d["cache_read"] += cr
                            d["output"] += out
                            if surface == "App":
                                d["app_out"] += out
                            else:
                                d["cli_out"] += out
                            d["families"][model_family(model)] += out

                            mm = by_model[model or "unlabeled"]
                            mm["turns"] += 1
                            mm["uncached_in"] += inp
                            mm["cache_read"] += cr
                            mm["output"] += out
            except Exception:
                continue

    daily_rows = []
    for day in sorted(by_day.keys()):
        d = by_day[day]
        tot_prompt = d["uncached_in"] + d["cache_read"]
        tot_all = tot_prompt + d["output"]
        cache_pct = (d["cache_read"] / tot_prompt * 100.0) if tot_prompt > 0 else 0.0
        top_fam = sorted(d["families"].items(), key=lambda kv: -kv[1])[:2]
        daily_rows.append({
            "date": day,
            "convs": len(d["convs"]),
            "turns": d["turns"],
            "uncached_in": d["uncached_in"],
            "cache_read": d["cache_read"],
            "output": d["output"],
            "total": tot_all,
            "cache_pct": round(cache_pct, 1),
            "app_out": d["app_out"],
            "cli_out": d["cli_out"],
            "top_families": [(k, v) for k, v in top_fam],
        })

    model_rows = []
    for m, v in sorted(by_model.items(), key=lambda kv: -(kv[1]["uncached_in"] + kv[1]["cache_read"] + kv[1]["output"])):
        tot_p = v["uncached_in"] + v["cache_read"]
        model_rows.append({
            "model": m,
            "turns": v["turns"],
            "uncached_in": v["uncached_in"],
            "cache_read": v["cache_read"],
            "output": v["output"],
            "total": tot_p + v["output"],
            "cache_pct": round(v["cache_read"] / tot_p * 100.0, 1) if tot_p > 0 else 0.0,
        })

    return {
        "files_scanned": files_scanned,
        "timezone": datetime.now().astimezone().tzname(),
        "include_unlabeled": include_unlabeled,
        "categories": dict(by_category),
        "unlabeled_by_day": dict(sorted(unlabeled_by_day.items())),
        "daily": daily_rows,
        "by_model": model_rows,
    }


def print_report(rep: dict):
    tz = rep["timezone"]
    scope = "Gemini + Unlabeled(11/15-18)" if rep["include_unlabeled"] else "Gemini Only (strictly model=gemini-*)"
    print(f"Gemini Daily Token Usage ({scope}, TZ={tz}, {rep['files_scanned']} transcript files)")
    print()

    # Category summary
    print("=== Category Reconciliation (All AGY Transcripts) ===")
    print(f"{'Category':<14} {'Turns':>7} {'Uncached In':>12} {'Cache Read':>12} {'Output':>10} {'Total':>12}")
    print("-" * 72)
    for cat in ("gemini", "unlabeled", "3p", "other"):
        if cat not in rep["categories"]:
            continue
        c = rep["categories"][cat]
        tot = c["uncached_in"] + c["cache_read"] + c["output"]
        print(
            f"{cat:<14} {c['turns']:>7} {fmt_tok(c['uncached_in']):>12} {fmt_tok(c['cache_read']):>12} "
            f"{fmt_tok(c['output']):>10} {fmt_tok(tot):>12}"
        )

    # Daily table
    print("\n=== Daily Breakdown ===")
    print(
        f"{'Date':<11} {'Convs':>5} {'Turns':>6} {'UncachedIn':>11} {'CacheRead':>11} "
        f"{'Output':>9} {'Total':>10} {'Cache%':>7}  Top Output Families"
    )
    print("-" * 100)
    sum_turns = sum_in = sum_cr = sum_out = 0
    for r in rep["daily"]:
        sum_turns += r["turns"]
        sum_in += r["uncached_in"]
        sum_cr += r["cache_read"]
        sum_out += r["output"]
        fams = ", ".join(f"{k}:{fmt_tok(v)}" for k, v in r["top_families"])
        print(
            f"{r['date']:<11} {r['convs']:>5} {r['turns']:>6} {fmt_tok(r['uncached_in']):>11} "
            f"{fmt_tok(r['cache_read']):>11} {fmt_tok(r['output']):>9} {fmt_tok(r['total']):>10} "
            f"{r['cache_pct']:>6.1f}%  {fams}"
        )
    tot_all = sum_in + sum_cr + sum_out
    tot_p = sum_in + sum_cr
    avg_c = (sum_cr / tot_p * 100.0) if tot_p > 0 else 0.0
    print("-" * 100)
    print(
        f"{'TOTAL':<11} {'-':>5} {sum_turns:>6} {fmt_tok(sum_in):>11} "
        f"{fmt_tok(sum_cr):>11} {fmt_tok(sum_out):>9} {fmt_tok(tot_all):>10} {avg_c:>6.1f}%"
    )

    if not rep["include_unlabeled"] and rep["unlabeled_by_day"]:
        print("\nNote: Pre-schema unlabeled AGY turns (2026-11-15..18, before `model` field existed) excluded above:")
        for day, u in rep["unlabeled_by_day"].items():
            tot = u["uncached_in"] + u["cache_read"] + u["output"]
            print(f"  {day}: {u['turns']} turns | uncached={fmt_tok(u['uncached_in'])} cache={fmt_tok(u['cache_read'])} out={fmt_tok(u['output'])} total={fmt_tok(tot)}")

    print("\n=== By Gemini Model ===")
    print(f"{'Model':<32} {'Turns':>6} {'UncachedIn':>11} {'CacheRead':>11} {'Output':>9} {'Total':>10} {'Cache%':>7}")
    print("-" * 92)
    for m in rep["by_model"]:
        print(
            f"{m['model']:<32} {m['turns']:>6} {fmt_tok(m['uncached_in']):>11} {fmt_tok(m['cache_read']):>11} "
            f"{fmt_tok(m['output']):>9} {fmt_tok(m['total']):>10} {m['cache_pct']:>6.1f}%"
        )


def main():
    ap = argparse.ArgumentParser(description="Daily Gemini token consumption breakdown (local timezone).")
    ap.add_argument("--include-unlabeled", action="store_true", help="Include Nov 15-18 unlabeled AGY turns")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rep = collect(include_unlabeled=args.include_unlabeled)
    if args.json:
        json.dump(rep, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        print_report(rep)


if __name__ == "__main__":
    main()
