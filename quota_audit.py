#!/usr/bin/env python3
"""
AGY Subscription Quota Forensics & Silent-Nerf Detector (`agy-meter quota-fit`).

Reads:
  - ~/.gemini/antigravity/telemetry/quota_history.jsonl (append-only official CLI quota snapshots)
  - ~/.gemini/antigravity/telemetry/agy_quota.json (latest snapshot fallback)
  - ~/.gemini/antigravity/brain/* & ~/.gemini/antigravity-cli/brain/* (raw transcript.jsonl)

Core idea:
  Raw token counts drift wildly (+50%+) whenever your model mix shifts between Pro-tier
  (Neon/Carbon) and Flash-tier (Hydrogen). Instead, we compute BOTH:
    1. Effective Token Capacity at your current mix (Implied 100% Output & Total tokens)
    2. Model-Mix-Invariant Compute Equivalent (`USD*` using fixed proxy API rates)
    3. Structural Ratio `Δ(gemini-5h) / Δ(gemini-weekly)` (currently locked at 4.00x)

  Any sustained >20% drop in Compute Equivalent (with used >= 5%) or shift in the 5h:7d
  structural ratio is an objective, model-mix-invariant signal of a quota nerf.
"""

from __future__ import annotations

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
TELEMETRY_DIR = HOME / ".gemini/antigravity/telemetry"
QUOTA_HISTORY_FILE = TELEMETRY_DIR / "quota_history.jsonl"
QUOTA_LATEST_FILE = TELEMETRY_DIR / "agy_quota.json"
QUOTA_FIT_CACHE = TELEMETRY_DIR / "quota_fit_cache.json"
AGY_SOURCES = [
    HOME / ".gemini/antigravity/brain",
    HOME / ".gemini/antigravity-cli/brain",
]

# Fixed proxy compute weights ($ per 1M tokens: uncached_in, cache_read, output).
# Keeping these constants FIXED turns them into a model-mix-invariant compute ruler.
PROXY_RATES = {
    "neon": (2.00, 0.20, 12.00),
    "carbon": (2.00, 0.20, 12.00),
    "argon": (2.00, 0.20, 12.00),
    "hydrogen": (0.50, 0.05, 3.00),
    "other_gemini": (0.50, 0.05, 3.00),
    "opus": (5.00, 0.50, 25.00),
    "sonnet": (3.00, 0.30, 15.00),
    "other_3p": (3.00, 0.30, 15.00),
}

BUCKET_DURATION_S = {
    "gemini-5h": 5 * 3600,
    "3p-5h": 5 * 3600,
    "gemini-weekly": 7 * 86400,
    "3p-weekly": 7 * 86400,
}


def parse_iso_ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def classify_model_family(model: str) -> tuple[str, str]:
    """Return (group, family) where group is 'gemini' | '3p' | 'other'."""
    m = (model or "").lower()
    if m.startswith("gemini"):
        if "neon" in m:
            return "gemini", "neon"
        if "carbon" in m:
            return "gemini", "carbon"
        if "argon" in m:
            return "gemini", "argon"
        if "hydrogen" in m:
            return "gemini", "hydrogen"
        return "gemini", "other_gemini"
    if m.startswith("claude") or m.startswith("gpt"):
        if "opus" in m:
            return "3p", "opus"
        if "sonnet" in m:
            return "3p", "sonnet"
        return "3p", "other_3p"
    return "other", "other"


def load_snapshots() -> list[dict]:
    snaps = []
    if QUOTA_HISTORY_FILE.exists():
        try:
            with QUOTA_HISTORY_FILE.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict) and obj.get("updated_at") and isinstance(obj.get("quota"), dict):
                            snaps.append(obj)
                    except Exception:
                        continue
        except Exception:
            pass
    if QUOTA_LATEST_FILE.exists():
        try:
            latest = json.loads(QUOTA_LATEST_FILE.read_text(encoding="utf-8"))
            if isinstance(latest, dict) and latest.get("updated_at") and isinstance(latest.get("quota"), dict):
                if not snaps or abs(float(latest["updated_at"]) - float(snaps[-1]["updated_at"])) > 1.0:
                    snaps.append(latest)
        except Exception:
            pass
    snaps.sort(key=lambda x: float(x["updated_at"]))
    return snaps


def load_agy_events(since_ts: float) -> list[dict]:
    events = []
    seen = set()
    for brain_dir in AGY_SOURCES:
        if not brain_dir.exists():
            continue
        for fp in glob.glob(str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")):
            try:
                if os.path.getmtime(fp) < since_ts:
                    continue
            except OSError:
                continue
            cid = Path(fp).parents[2].name
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    for line in f:
                        if '"PLANNER_RESPONSE"' not in line:
                            continue
                        obj = json.loads(line)
                        if obj.get("type") != "PLANNER_RESPONSE":
                            continue
                        ts_s = obj.get("created_at")
                        if not ts_s:
                            continue
                        ot = int(obj.get("output_tokens") or 0)
                        dk = (cid, obj.get("step_index"), ts_s, ot)
                        if dk in seen:
                            continue
                        seen.add(dk)
                        ts = parse_iso_ts(ts_s)
                        if ts < since_ts:
                            continue
                        grp, fam = classify_model_family(obj.get("model") or "")
                        if grp == "other":
                            continue
                        events.append({
                            "ts": ts,
                            "group": grp,
                            "family": fam,
                            "in": int(obj.get("input_tokens") or 0),
                            "cr": int(obj.get("cache_read_tokens") or 0),
                            "out": ot,
                        })
            except Exception:
                continue
    return events


def sum_interval(events: list[dict], t0: float, t1: float, group: str) -> dict:
    turns = ti = tc = to = 0
    usd = 0.0
    fam_out = defaultdict(int)
    for e in events:
        if e["group"] != group or not (t0 <= e["ts"] <= t1):
            continue
        turns += 1
        ti += e["in"]
        tc += e["cr"]
        to += e["out"]
        fam_out[e["family"]] += e["out"]
        r_in, r_cr, r_out = PROXY_RATES.get(e["family"], (1.0, 0.1, 6.0))
        usd += (e["in"] * r_in + e["cr"] * r_cr + e["out"] * r_out) / 1e6
    return {
        "turns": turns,
        "in": ti,
        "cr": tc,
        "out": to,
        "total": ti + tc + to,
        "usd": usd,
        "fam_out": dict(fam_out),
    }


def analyze_quotas(force: bool = False) -> dict:
    now = time.time()
    snaps = load_snapshots()
    latest_snap_ts = float(snaps[-1]["updated_at"]) if snaps else 0.0

    if not force:
        try:
            if QUOTA_FIT_CACHE.exists():
                cached = json.loads(QUOTA_FIT_CACHE.read_text(encoding="utf-8"))
                if (
                    (now - float(cached.get("computed_at") or 0)) < 120.0
                    and cached.get("latest_snap_ts") == latest_snap_ts
                    and cached.get("snapshot_count") == len(snaps)
                ):
                    return cached
        except Exception:
            pass

    if not snaps:
        return {"available": False, "snapshot_count": 0, "windows": [], "ratios": [], "summary": None}

    # Find earliest window start across all snapshots so we only scan needed transcripts
    earliest_ts = now - 14 * 86400
    for sn in snaps:
        for bid, b in (sn.get("quota") or {}).items():
            rt_s = (b or {}).get("reset_time") or ""
            dur = BUCKET_DURATION_S.get(bid)
            if dur and rt_s and not rt_s.startswith("1970-"):
                try:
                    earliest_ts = min(earliest_ts, parse_iso_ts(rt_s) - dur - 60)
                except Exception:
                    pass

    events = load_agy_events(earliest_ts)

    # Group snapshots by (bucket_id, reset_time) -> pick the snapshot with highest used_fraction per unique window
    best_per_window = {}
    for sn in snaps:
        sn_ts = float(sn["updated_at"])
        for bid, b in (sn.get("quota") or {}).items():
            if bid not in BUCKET_DURATION_S or not isinstance(b, dict):
                continue
            rem = b.get("remaining_fraction")
            rt_s = b.get("reset_time") or ""
            if rem is None or not rt_s or rt_s.startswith("1970-"):
                continue
            used = max(0.0, min(1.0, 1.0 - float(rem)))
            key = (bid, rt_s)
            prev = best_per_window.get(key)
            if prev is None or used > prev["used"] or (used == prev["used"] and sn_ts > prev["snap_ts"]):
                best_per_window[key] = {
                    "bucket": bid,
                    "reset_time": rt_s,
                    "snap_ts": sn_ts,
                    "used": used,
                    "remaining": float(rem),
                }

    windows = []
    for (bid, rt_s), w in sorted(best_per_window.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        dur = BUCKET_DURATION_S[bid]
        rt = parse_iso_ts(rt_s)
        win_start = rt - dur
        grp = "gemini" if bid.startswith("gemini") else "3p"
        s = sum_interval(events, win_start, w["snap_ts"], grp)
        used = w["used"]
        if used < 0.01 or s["turns"] < 5:
            continue
        imp_out = s["out"] / used
        imp_in = s["in"] / used
        imp_tot = s["total"] / used
        imp_usd = s["usd"] / used
        rem_out_est = imp_out * w["remaining"]
        windows.append({
            "bucket": bid,
            "window_start": datetime.fromtimestamp(win_start).astimezone().strftime("%m-%d %H:%M"),
            "snapshot_at": datetime.fromtimestamp(w["snap_ts"]).astimezone().strftime("%m-%d %H:%M"),
            "reset_time": rt_s,
            "is_current": rt > now,
            "used_pct": round(used * 100.0, 2),
            "remaining_pct": round(w["remaining"] * 100.0, 2),
            "turns": s["turns"],
            "used_out": s["out"],
            "used_total": s["total"],
            "implied_100_out": int(round(imp_out)),
            "implied_100_in": int(round(imp_in)),
            "implied_100_total": int(round(imp_tot)),
            "implied_100_usd": round(imp_usd, 1),
            "est_remaining_out": int(round(rem_out_est)),
            "fam_out": s["fam_out"],
        })

    # Compute exact structural ratio Δ(gemini-5h) / Δ(gemini-weekly) across consecutive snapshots in the same 5h & 7d windows
    ratios = []
    for i in range(1, len(snaps)):
        q0 = snaps[i - 1].get("quota") or {}
        q1 = snaps[i].get("quota") or {}
        b5_0, b5_1 = q0.get("gemini-5h"), q1.get("gemini-5h")
        b7_0, b7_1 = q0.get("gemini-weekly"), q1.get("gemini-weekly")
        if all(isinstance(x, dict) for x in (b5_0, b5_1, b7_0, b7_1)):
            if b5_0.get("reset_time") == b5_1.get("reset_time") and b7_0.get("reset_time") == b7_1.get("reset_time"):
                d5 = float(b5_0["remaining_fraction"]) - float(b5_1["remaining_fraction"])
                d7 = float(b7_0["remaining_fraction"]) - float(b7_1["remaining_fraction"])
                if d5 >= 0.005 and d7 >= 0.001:
                    ratios.append({
                        "t0": datetime.fromtimestamp(float(snaps[i - 1]["updated_at"])).astimezone().strftime("%m-%d %H:%M"),
                        "t1": datetime.fromtimestamp(float(snaps[i]["updated_at"])).astimezone().strftime("%m-%d %H:%M"),
                        "d5_pct": round(d5 * 100.0, 3),
                        "d7_pct": round(d7 * 100.0, 3),
                        "ratio": round(d5 / d7, 4),
                    })

    # Build concise summary + silent-nerf drift detection (for AgyMeter UI)
    g7 = [w for w in windows if w["bucket"] == "gemini-weekly" and w["used_pct"] >= 5.0]
    g5 = [w for w in windows if w["bucket"] == "gemini-5h" and w["used_pct"] >= 5.0]
    p7 = [w for w in windows if w["bucket"] == "3p-weekly" and w["used_pct"] >= 5.0]

    g7_cur = g7[-1] if g7 else None
    g5_cur = g5[-1] if g5 else None
    g7_base_usd = round(statistics.median(w["implied_100_usd"] for w in g7), 1) if g7 else None
    g5_base_usd = round(statistics.median(w["implied_100_usd"] for w in g5), 1) if g5 else None
    p7_base_usd = round(statistics.median(w["implied_100_usd"] for w in p7), 1) if p7 else None

    drift_pct = None
    nerf_alert = False
    if g7_cur and len(g7) >= 2:
        prev_base = statistics.median(w["implied_100_usd"] for w in g7[:-1])
        if prev_base > 0:
            drift_pct = round((g7_cur["implied_100_usd"] - prev_base) / prev_base * 100.0, 1)
            nerf_alert = drift_pct <= -20.0

    ratio_med = round(statistics.median(r["ratio"] for r in ratios), 2) if ratios else (
        round(g7_base_usd / g5_base_usd, 2) if (g7_base_usd and g5_base_usd and g5_base_usd > 0) else None
    )

    summary = {
        "g7_cur_usd": g7_cur["implied_100_usd"] if g7_cur else g7_base_usd,
        "g7_base_usd": g7_base_usd,
        "g7_cur_out": g7_cur["implied_100_out"] if g7_cur else None,
        "g7_cur_total": g7_cur["implied_100_total"] if g7_cur else None,
        "g7_rem_out": g7_cur["est_remaining_out"] if g7_cur else None,
        "g7_windows": len(g7),
        "g5_base_usd": g5_base_usd,
        "g5_cur_out": g5_cur["implied_100_out"] if g5_cur else None,
        "p7_base_usd": p7_base_usd,
        "ratio_7d_to_5h": ratio_med,
        "drift_pct": drift_pct,
        "nerf_alert": nerf_alert,
    }

    report = {
        "available": bool(windows),
        "computed_at": now,
        "latest_snap_ts": latest_snap_ts,
        "snapshot_count": len(snaps),
        "windows": windows,
        "ratios": ratios,
        "summary": summary,
    }

    try:
        QUOTA_FIT_CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = QUOTA_FIT_CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(report), encoding="utf-8")
        tmp.replace(QUOTA_FIT_CACHE)
    except Exception:
        pass

    return report


def fmt_tok(n: int | None) -> str:
    if n is None:
        return "-"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(n)


def print_report(rep: dict):
    print(f"AGY Subscription Quota Forensics ({rep['snapshot_count']} recorded snapshots)")
    if not rep.get("available"):
        print("  No quota windows with >=1% usage recorded yet. Run `agy-meter sync` periodically.")
        return

    sm = rep["summary"]
    drift_str = f"{sm['drift_pct']:+.1f}%" if sm["drift_pct"] is not None else "n/a (need >=2 weeks)"
    status = "⚠ POSSIBLE NERF (>20% drop)" if sm["nerf_alert"] else "STABLE"
    print(
        f"Status: {status} | Weekly Compute Eq: ~${sm['g7_cur_usd']:.0f} (base ~${sm['g7_base_usd']:.0f}, drift {drift_str}) | "
        f"5h Base: ~${sm['g5_base_usd'] or 0:.0f} | 7d/5h Ratio: {sm['ratio_7d_to_5h']}x"
    )
    if sm["g7_rem_out"]:
        print(f"Current Mix Est Remaining (Gemini 7d): ~{fmt_tok(sm['g7_rem_out'])} output tokens left")

    print("\n=== Per-Window Implied 100% Capacity Audit ===")
    print(
        f"{'Bucket':<14} {'Win Start':<12} {'Snap At':<12} {'Used%':>6} {'Turns':>6} "
        f"{'100% Out':>9} {'100% Tot':>9} {'100% Eq$':>9}  Status"
    )
    print("-" * 94)
    for w in rep["windows"]:
        tag = "CURRENT" if w["is_current"] else "CLOSED"
        print(
            f"{w['bucket']:<14} {w['window_start']:<12} {w['snapshot_at']:<12} {w['used_pct']:5.1f}% "
            f"{w['turns']:>6} {fmt_tok(w['implied_100_out']):>9} {fmt_tok(w['implied_100_total']):>9} "
            f"${w['implied_100_usd']:>7.0f}  {tag}"
        )

    if rep["ratios"]:
        print("\n=== Exact Δ(5h) / Δ(7d) Structural Ratio Checks (Immune to Model Mix & Multi-Device) ===")
        for r in rep["ratios"][-8:]:
            print(f"  {r['t0']} -> {r['t1']}: Δ5h={r['d5_pct']:.3f}% / Δ7d={r['d7_pct']:.3f}% => {r['ratio']:.4f}x")


def main():
    ap = argparse.ArgumentParser(description="Reverse-estimate AGY 100% subscription quota & detect silent nerfs.")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rep = analyze_quotas(force=args.no_cache)
    if args.json:
        json.dump(rep, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        print_report(rep)


if __name__ == "__main__":
    main()
