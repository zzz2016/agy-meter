#!/usr/bin/env python3
"""
Fast Live-Session Throughput Monitor (AGY App + AGY CLI + Codex).

Only scans conversations modified within `--window-min` minutes (default 10m)
so polling takes ~15-30ms with zero historical bloat.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HOME = Path.home()
AGY_SOURCES = [
    ("AGY App", HOME / ".gemini/antigravity/brain"),
    ("AGY CLI", HOME / ".gemini/antigravity-cli/brain"),
]
CODEX_SESSIONS = HOME / ".codex/sessions"
HOOK_LOG = HOME / ".gemini/antigravity/telemetry/throughput.jsonl"
AGY_QUOTA_FILE = HOME / ".gemini/antigravity/telemetry/agy_quota.json"
BURN_CACHE_FILE = HOME / ".gemini/antigravity/telemetry/burn_cache.json"


def parse_iso_ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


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
        ("claude-opus-5-5-", "Opus-"),
        ("claude-sonnet-5-5-", "Sonnet-"),
        ("gemini-pro-orchestrator-", "Orch-"),
    ]
    for prefix, short in replacements:
        if m.startswith(prefix):
            suffix = m[len(prefix):]
            abbr = {"xhigh": "XH", "high": "H", "medium": "M", "low": "L"}.get(suffix, suffix)
            return f"{short}{abbr}"
    return model[:16]


def clean_title(raw: str, fallback: str) -> str:
    if not raw:
        return fallback
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = re.sub(r"\s+", " ", txt).strip()
    if not txt:
        return fallback
    return (txt[:32] + "…") if len(txt) > 33 else txt


def load_recent_hook_records(since_ts: float) -> dict:
    records = {}
    if not HOOK_LOG.exists():
        return records
    try:
        # Read only tail of file for speed
        with HOOK_LOG.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 131072))
            lines = f.read().decode("utf-8", errors="ignore").splitlines()
        for line in lines:
            line = line.strip()
            if not line or not line.startswith("{"):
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


def parse_agy_session(fp: str, surface: str, hook_map: dict, now: float) -> dict | None:
    try:
        mtime = os.path.getmtime(fp)
    except OSError:
        return None
    cid = Path(fp).parents[2].name
    try:
        with open(fp, "r", encoding="utf-8") as f:
            steps = [json.loads(l) for l in f if l.strip()]
    except Exception:
        return None
    if not steps:
        return None

    # Extract readable title from first USER_INPUT
    first_user = next((s for s in steps if s.get("type") == "USER_INPUT" and s.get("content")), None)
    title = clean_title(first_user.get("content", "") if first_user else "", cid[:8])

    idle_s = max(0.0, now - mtime)
    last_step = steps[-1]
    is_running = (idle_s <= 25.0) and (
        last_step.get("type") in ("USER_INPUT", "GENERIC") or last_step.get("status") != "DONE"
    )

    turns = []
    latest_model = "unknown"
    for i, s in enumerate(steps):
        if s.get("type") != "PLANNER_RESPONSE":
            continue
        if s.get("model"):
            latest_model = s["model"]
        out_tok = int(s.get("output_tokens") or 0)
        if out_tok < 20:
            continue
        inp_tok = int(s.get("input_tokens") or 0)
        cache_tok = int(s.get("cache_read_tokens") or 0)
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
        hk = hook_map.get((cid, step_idx))
        if hk and hk.get("model_duration_ms") and hk["model_duration_ms"] >= 200:
            dt = hk["model_duration_ms"] / 1000.0
            precision = "ms"
        elif i + 1 < len(steps) and steps[i + 1].get("type") == "GENERIC" and steps[i + 1].get("source") == "MODEL":
            # When a PLANNER_RESPONSE emits K parallel tool calls, each GENERIC step's created_at
            # is written as that tool call finishes streaming. Use the K-th (last) tool call step
            # so output_tokens across all parallel calls aligns with the true stream completion time.
            num_calls = len(s.get("tool_calls") or [])
            j = i + 1
            last_gen_idx = j
            limit = min(len(steps), i + 1 + max(1, num_calls))
            while j < limit and steps[j].get("type") == "GENERIC" and steps[j].get("source") == "MODEL":
                last_gen_idx = j
                j += 1
            nxt_ts = steps[last_gen_idx].get("created_at")
            if nxt_ts:
                try:
                    d = parse_iso_ts(nxt_ts) - t0
                    if 1.0 <= d <= 600.0:
                        dt = d
                        precision = "1s"
                except Exception:
                    pass
        elif i == len(steps) - 1 and not s.get("tool_calls"):
            d = mtime - t0
            if 1.0 <= d <= 600.0:
                dt = d
                precision = "est"

        if dt is None or dt <= 0:
            continue

        total_in = inp_tok + cache_tok
        cache_pct = round(cache_tok / total_in * 100.0, 0) if total_in > 0 else 0.0
        turns.append({
            "step_index": step_idx,
            "time_hm": datetime.fromtimestamp(t0).strftime("%H:%M:%S"),
            "timestamp": t0,
            "tps": round(out_tok / dt, 1),
            "output_tokens": out_tok,
            "duration_s": round(dt, 1),
            "cache_pct": int(cache_pct),
            "precision": precision,
        })

    if not turns and not is_running:
        return None

    recent_turns = list(reversed(turns[-4:]))
    latest_turn = recent_turns[0] if recent_turns else None
    sess_p50 = round(statistics.median(t["tps"] for t in turns[-12:]), 1) if turns else None
    out_60s = sum(
        t["output_tokens"] for t in turns
        if (t["timestamp"] + t["duration_s"]) >= (now - 60.0)
    )

    return {
        "id": cid,
        "surface": surface,
        "title": title,
        "model": latest_model,
        "model_short": short_model(latest_model),
        "is_running": is_running,
        "idle_s": round(idle_s, 1),
        "mtime": mtime,
        "turn_count": len(turns),
        "latest_tps": latest_turn["tps"] if latest_turn else None,
        "session_p50_tps": sess_p50,
        "latest_out_tokens": latest_turn["output_tokens"] if latest_turn else 0,
        "latest_duration_s": latest_turn["duration_s"] if latest_turn else 0.0,
        "latest_cache_pct": latest_turn["cache_pct"] if latest_turn else 0,
        "latest_t_start": latest_turn["timestamp"] if latest_turn else None,
        "latest_t_end": (latest_turn["timestamp"] + latest_turn["duration_s"]) if latest_turn else None,
        "out_60s": out_60s,
        "recent_turns": recent_turns,
    }


def parse_codex_session(fp: str, now: float) -> dict | None:
    try:
        mtime = os.path.getmtime(fp)
    except OSError:
        return None
    cid = Path(fp).stem[-36:]
    cur_model = "codex"
    title = ""
    t_start = None
    saw_tool_call = False
    turns = []
    seen_rids = set()
    last_etype = None

    try:
        with open(fp, "r", encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                ts_str = obj.get("timestamp")
                ts = parse_iso_ts(ts_str) if ts_str else None
                etype = obj.get("type")
                payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
                ptype = payload.get("type")
                last_etype = f"{etype}:{ptype}"

                if etype == "turn_context":
                    if payload.get("model"):
                        cur_model = str(payload["model"])
                    if ts is not None:
                        t_start = ts
                        saw_tool_call = False
                elif etype == "event_msg" and ptype == "item_completed":
                    item = payload.get("item") or {}
                    if item.get("type") == "UserMessage":
                        if not title:
                            # Extract text from content list if present
                            for c in (item.get("content") or []):
                                if isinstance(c, dict) and c.get("text"):
                                    title = clean_title(c["text"], cid[:8])
                                    break
                        if ts is not None:
                            t_start = ts
                            saw_tool_call = False
                elif etype == "response_item":
                    if ptype in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
                        if ts is not None:
                            t_start = ts
                            saw_tool_call = False
                    elif ptype == "message" and payload.get("role") == "user":
                        if not title:
                            for c in (payload.get("content") or []):
                                if isinstance(c, dict) and c.get("text"):
                                    title = clean_title(c["text"], cid[:8])
                                    break
                        if ts is not None:
                            t_start = ts
                            saw_tool_call = False
                    elif ptype in ("function_call", "custom_tool_call"):
                        saw_tool_call = True
                elif etype == "token_usage_record":
                    rid = payload.get("response_id")
                    if rid and rid in seen_rids:
                        continue
                    if rid:
                        seen_rids.add(rid)
                    usage = payload.get("usage") or {}
                    out_tok = int(usage.get("output_tokens") or 0)
                    inp_tok = int(usage.get("input_tokens") or 0)
                    cached_tok = int(usage.get("cached_input_tokens") or 0)
                    if ts is not None and t_start is not None and out_tok >= 20:
                        dt = ts - t_start
                        if 0.2 <= dt <= 600.0:
                            cache_pct = int(round(cached_tok / inp_tok * 100.0)) if inp_tok > 0 else 0
                            turns.append({
                                "step_index": len(turns) + 1,
                                "time_hm": datetime.fromtimestamp(ts).strftime("%H:%M:%S"),
                                "timestamp": ts,
                                "tps": round(out_tok / dt, 1),
                                "output_tokens": out_tok,
                                "duration_s": round(dt, 1),
                                "cache_pct": cache_pct,
                                "precision": "ms",
                            })
                    if ts is not None and not saw_tool_call:
                        t_start = ts
    except Exception:
        return None

    idle_s = max(0.0, now - mtime)
    is_running = (idle_s <= 25.0) and (last_etype != "event_msg:task_complete")
    if not turns and not is_running:
        return None

    recent_turns = list(reversed(turns[-4:]))
    latest_turn = recent_turns[0] if recent_turns else None
    sess_p50 = round(statistics.median(t["tps"] for t in turns[-12:]), 1) if turns else None
    out_60s = sum(
        t["output_tokens"] for t in turns
        if t["timestamp"] >= (now - 60.0)
    )

    return {
        "id": cid,
        "surface": "Codex",
        "title": title or cid[:8],
        "model": cur_model,
        "model_short": cur_model[:14],
        "is_running": is_running,
        "idle_s": round(idle_s, 1),
        "mtime": mtime,
        "turn_count": len(turns),
        "latest_tps": latest_turn["tps"] if latest_turn else None,
        "session_p50_tps": sess_p50,
        "latest_out_tokens": latest_turn["output_tokens"] if latest_turn else 0,
        "latest_duration_s": latest_turn["duration_s"] if latest_turn else 0.0,
        "latest_cache_pct": latest_turn["cache_pct"] if latest_turn else 0,
        "latest_t_start": (latest_turn["timestamp"] - latest_turn["duration_s"]) if latest_turn else None,
        "latest_t_end": latest_turn["timestamp"] if latest_turn else None,
        "out_60s": out_60s,
        "recent_turns": recent_turns,
    }


def fmt_duration_short(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        h = s // 3600
        m = (s % 3600) // 60
        return f"{h}h{m:02d}m" if m else f"{h}h"
    d = s // 86400
    h = (s % 86400) // 3600
    return f"{d}d{h}h" if h else f"{d}d"


def fmt_window_label(window_minutes: int | None) -> str:
    if not window_minutes:
        return "Quota"
    if window_minutes == 300:
        return "5h"
    if window_minutes == 10080:
        return "7d"
    if window_minutes % 1440 == 0:
        return f"{window_minutes // 1440}d"
    if window_minutes % 60 == 0:
        return f"{window_minutes // 60}h"
    return f"{window_minutes}m"


def load_agy_official_quota(now: float) -> dict:
    if not AGY_QUOTA_FILE.exists():
        return {"synced": False, "plan_tier": None, "age_s": None, "buckets": []}
    try:
        raw = json.loads(AGY_QUOTA_FILE.read_text(encoding="utf-8"))
        updated_at = float(raw.get("updated_at") or 0)
        qmap = raw.get("quota") or {}
        order = {"gemini-5h": 0, "gemini-weekly": 1, "3p-5h": 2, "3p-weekly": 3}
        labels = {
            "gemini-5h": "Gemini 5h",
            "gemini-weekly": "Gemini 7d",
            "3p-5h": "3P 5h",
            "3p-weekly": "3P 7d",
        }
        buckets = []
        for bid in sorted(qmap.keys(), key=lambda k: (order.get(k, 99), k)):
            b = qmap[bid]
            if not isinstance(b, dict) or b.get("disabled"):
                continue
            rem_frac = b.get("remaining_fraction")
            if rem_frac is None:
                continue
            rem_pct = max(0.0, min(100.0, float(rem_frac) * 100.0))
            reset_str = ""
            rt_raw = b.get("reset_time") or ""
            if rt_raw and not rt_raw.startswith("1970-"):
                try:
                    rt = parse_iso_ts(rt_raw)
                    if rt > now:
                        reset_str = fmt_duration_short(rt - now)
                except Exception:
                    pass
            elif b.get("reset_in_seconds") and float(b["reset_in_seconds"]) > 0:
                rem_s = max(0.0, float(b["reset_in_seconds"]) - max(0.0, now - updated_at))
                if rem_s > 0:
                    reset_str = fmt_duration_short(rem_s)
            label = labels.get(bid, bid.replace("gemini-", "AGY ").replace("weekly", "7d"))
            buckets.append({
                "id": bid,
                "label": label,
                "remaining_pct": round(rem_pct, 1),
                "reset_str": reset_str,
            })
        return {
            "synced": bool(buckets),
            "plan_tier": raw.get("plan_tier"),
            "age_s": round(max(0.0, now - updated_at), 0),
            "buckets": buckets,
        }
    except Exception:
        return {"synced": False, "plan_tier": None, "age_s": None, "buckets": []}


def load_agy_local_burn(now: float, force: bool = False) -> dict:
    """Compute strictly-Gemini 5h + 7-day daily token usage (local TZ) with 30s disk cache."""
    local_now = datetime.fromtimestamp(now).astimezone()
    today_str = local_now.strftime("%Y-%m-%d")
    day_keys = [(local_now - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(6, -1, -1)]
    day_set = set(day_keys)

    if not force:
        try:
            if BURN_CACHE_FILE.exists():
                cached = json.loads(BURN_CACHE_FILE.read_text(encoding="utf-8"))
                if (
                    (now - float(cached.get("computed_at") or 0)) < 120.0
                    and cached.get("cache_ver") == 2
                    and cached.get("today_date") == today_str
                ):
                    return cached
        except Exception:
            pass

    cut_5h = now - 5 * 3600
    # Start of earliest day in local timezone
    earliest_dt = (local_now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    cut_earliest = earliest_dt.timestamp()

    out_5h = turns_5h = 0
    seen_step = set()
    by_day = {k: {"uncached_in": 0, "cache_read": 0, "output": 0, "turns": 0} for k in day_keys}

    for _, brain_dir in AGY_SOURCES:
        if not brain_dir.exists():
            continue
        for fp in glob.glob(str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")):
            try:
                if os.path.getmtime(fp) < cut_earliest:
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
                        model = (obj.get("model") or "").lower()
                        if not model.startswith("gemini"):
                            continue
                        sidx = obj.get("step_index")
                        ts_s = obj.get("created_at")
                        if not ts_s:
                            continue
                        inp = int(obj.get("input_tokens") or 0)
                        cr = int(obj.get("cache_read_tokens") or 0)
                        ot = int(obj.get("output_tokens") or 0)
                        dk = (cid, sidx, ts_s, ot)
                        if dk in seen_step:
                            continue
                        seen_step.add(dk)

                        dt = datetime.fromisoformat(ts_s.replace("Z", "+00:00")).astimezone()
                        ts = dt.timestamp()
                        if ts < cut_earliest:
                            continue

                        dstr = dt.strftime("%Y-%m-%d")
                        if dstr in day_set:
                            b = by_day[dstr]
                            b["uncached_in"] += inp
                            b["cache_read"] += cr
                            b["output"] += ot
                            b["turns"] += 1
                        if ts >= cut_5h:
                            out_5h += ot
                            turns_5h += 1
            except Exception:
                continue

    days = []
    out_7d = total_7d = turns_7d = 0
    for k in day_keys:
        b = by_day[k]
        tot = b["uncached_in"] + b["cache_read"] + b["output"]
        out_7d += b["output"]
        total_7d += tot
        turns_7d += b["turns"]
        days.append({
            "date": k,
            "label": "Today" if k == today_str else k[5:],
            "uncached_in": b["uncached_in"],
            "cache_read": b["cache_read"],
            "output": b["output"],
            "total": tot,
            "turns": b["turns"],
        })

    today_row = days[-1]
    res = {
        "cache_ver": 2,
        "computed_at": now,
        "today_date": today_str,
        "out_5h": out_5h,
        "turns_5h": turns_5h,
        "out_7d": out_7d,
        "total_7d": total_7d,
        "turns_7d": turns_7d,
        "today": today_row,
        "days": days,
    }
    try:
        BURN_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = BURN_CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(res), encoding="utf-8")
        tmp.replace(BURN_CACHE_FILE)
    except Exception:
        pass
    return res


def load_codex_rate_limits(now: float) -> dict:
    if not CODEX_SESSIONS.exists():
        return {"available": False, "buckets": [], "credits_balance": None, "observed_age_str": None}
    files = sorted(
        glob.glob(str(CODEX_SESSIONS / "**" / "*.jsonl"), recursive=True),
        key=lambda p: os.path.getmtime(p),
        reverse=True,
    )
    for fp in files[:5]:
        last_rl = None
        last_ts = None
        try:
            with open(fp, "r", encoding="utf-8") as f:
                for line in f:
                    if '"rate_limits"' not in line:
                        continue
                    try:
                        o = json.loads(line)
                        rl = (o.get("payload") or {}).get("rate_limits")
                        if isinstance(rl, dict) and (rl.get("primary") or rl.get("secondary")):
                            last_rl = rl
                            last_ts = o.get("timestamp")
                    except Exception:
                        continue
        except Exception:
            continue
        if last_rl:
            buckets = []
            for slot in ("primary", "secondary"):
                b = last_rl.get(slot)
                if not isinstance(b, dict) or b.get("used_percent") is None:
                    continue
                used = max(0.0, min(100.0, float(b["used_percent"])))
                rem = round(100.0 - used, 1)
                wlabel = fmt_window_label(b.get("window_minutes"))
                reset_str = ""
                if b.get("resets_at"):
                    try:
                        reset_str = fmt_duration_short(float(b["resets_at"]) - now)
                    except Exception:
                        pass
                buckets.append({
                    "id": f"codex-{wlabel}",
                    "label": f"Codex {wlabel}",
                    "remaining_pct": rem,
                    "reset_str": reset_str,
                })
            credits_val = None
            cred = last_rl.get("credits")
            if isinstance(cred, dict) and cred.get("balance"):
                try:
                    credits_val = round(float(cred["balance"]), 0)
                except Exception:
                    pass
            age_str = ""
            if last_ts:
                try:
                    age_str = fmt_duration_short(now - parse_iso_ts(last_ts))
                except Exception:
                    pass
            return {
                "available": bool(buckets),
                "buckets": buckets,
                "credits_balance": credits_val,
                "observed_age_str": age_str,
            }
    return {"available": False, "buckets": [], "credits_balance": None, "observed_age_str": None}


def _allocate_interval_to_buckets(
    t_start: float,
    t_end: float,
    tokens: int,
    origin: float,
    step_s: float,
    n_buckets: int,
    bucket_tokens: list[float],
):
    """Proportionally attribute a turn's output tokens across overlapping time buckets (exact conservation)."""
    if tokens <= 0 or t_end <= origin:
        return
    win_end = origin + step_s * n_buckets
    if t_start >= win_end:
        return
    dur = max(0.2, t_end - t_start)
    # Clamp interval to window
    lo = max(t_start, origin)
    hi = min(t_end, win_end)
    if hi <= lo:
        return
    first_idx = max(0, int((lo - origin) // step_s))
    last_idx = min(n_buckets - 1, int((hi - origin - 1e-9) // step_s))
    for k in range(first_idx, last_idx + 1):
        b0 = origin + k * step_s
        b1 = b0 + step_s
        ov = min(hi, b1) - max(lo, b0)
        if ov > 0:
            bucket_tokens[k] += tokens * (ov / dur)


def build_timeline_series(now: float, force: bool = False) -> dict:
    """
    Build proportional interval-attributed time-series for:
      - 30m: 30 x 1-minute buckets (sustained output tok/s & output tokens across AGY + Codex)
      - 6h:  24 x 15-minute buckets (aligns with 5h rolling quota window)
    Uses 15s cache for 6h scan; 30m is always fresh from recent files (<15ms).
    """
    step_30m = 60.0
    n_30m = 30
    end_30m = (int(now // step_30m) + 1) * step_30m
    origin_30m = end_30m - n_30m * step_30m

    step_6h = 900.0  # 15 min
    n_6h = 24
    end_6h = (int(now // step_6h) + 1) * step_6h
    origin_6h = end_6h - n_6h * step_6h

    tok_30m = [0.0] * n_30m
    tok_6h = [0.0] * n_6h

    hook_map = load_recent_hook_records(origin_6h)
    seen_step = set()

    # 1. AGY App + CLI transcripts modified within 6h
    for _, brain_dir in AGY_SOURCES:
        if not brain_dir.exists():
            continue
        for fp in glob.glob(str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")):
            try:
                mtime = os.path.getmtime(fp)
                if mtime < origin_6h:
                    continue
            except OSError:
                continue
            cid = Path(fp).parents[2].name
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    steps = [json.loads(l) for l in f if l.strip()]
            except Exception:
                continue
            for i, s in enumerate(steps):
                if s.get("type") != "PLANNER_RESPONSE":
                    continue
                out_tok = int(s.get("output_tokens") or 0)
                if out_tok <= 0:
                    continue
                ts_s = s.get("created_at")
                if not ts_s:
                    continue
                step_idx = int(s.get("step_index", i))
                dk = (cid, step_idx, ts_s, out_tok)
                if dk in seen_step:
                    continue
                seen_step.add(dk)
                try:
                    t0 = parse_iso_ts(ts_s)
                except Exception:
                    continue
                if t0 + 600.0 < origin_6h:
                    continue

                dt = None
                hk = hook_map.get((cid, step_idx))
                if hk and hk.get("model_duration_ms") and hk["model_duration_ms"] >= 200:
                    dt = hk["model_duration_ms"] / 1000.0
                elif i + 1 < len(steps) and steps[i + 1].get("type") == "GENERIC" and steps[i + 1].get("source") == "MODEL":
                    num_calls = len(s.get("tool_calls") or [])
                    j = i + 1
                    last_j = j
                    lim = min(len(steps), i + 1 + max(1, num_calls))
                    while j < lim and steps[j].get("type") == "GENERIC" and steps[j].get("source") == "MODEL":
                        last_j = j
                        j += 1
                    nxt_ts = steps[last_j].get("created_at")
                    if nxt_ts:
                        try:
                            d = parse_iso_ts(nxt_ts) - t0
                            if 0.5 <= d <= 600.0:
                                dt = d
                        except Exception:
                            pass
                elif i == len(steps) - 1 and not s.get("tool_calls"):
                    d = mtime - t0
                    if 0.5 <= d <= 600.0:
                        dt = d
                if dt is None:
                    dt = max(1.0, min(60.0, out_tok / 80.0))

                t1 = t0 + dt
                _allocate_interval_to_buckets(t0, t1, out_tok, origin_6h, step_6h, n_6h, tok_6h)
                _allocate_interval_to_buckets(t0, t1, out_tok, origin_30m, step_30m, n_30m, tok_30m)

    # 2. Codex sessions modified within 6h
    if CODEX_SESSIONS.exists():
        for fp in glob.glob(str(CODEX_SESSIONS / "**" / "*.jsonl"), recursive=True):
            try:
                if os.path.getmtime(fp) < origin_6h:
                    continue
            except OSError:
                continue
            s = parse_codex_session(fp, now)
            if not s:
                continue
            # Also parse all turns in last 6h cleanly via lightweight scan
            t_start = None
            saw_tc = False
            seen_rids = set()
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    for raw in f:
                        if not raw.strip():
                            continue
                        obj = json.loads(raw)
                        ts_s = obj.get("timestamp")
                        ts = parse_iso_ts(ts_s) if ts_s else None
                        et = obj.get("type")
                        pl = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
                        pt = pl.get("type")
                        if et == "turn_context" or (et == "event_msg" and pt == "item_completed" and (pl.get("item") or {}).get("type") == "UserMessage"):
                            if ts is not None:
                                t_start = ts; saw_tc = False
                        elif et == "response_item":
                            if pt in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
                                if ts is not None:
                                    t_start = ts; saw_tc = False
                            elif pt in ("function_call", "custom_tool_call"):
                                saw_tc = True
                        elif et == "token_usage_record":
                            rid = pl.get("response_id")
                            if rid and rid in seen_rids:
                                continue
                            if rid:
                                seen_rids.add(rid)
                            out_tok = int((pl.get("usage") or {}).get("output_tokens") or 0)
                            if ts is not None and out_tok > 0 and ts >= origin_6h:
                                dt = (ts - t_start) if (t_start and 0.2 <= (ts - t_start) <= 600.0) else max(1.0, out_tok / 35.0)
                                _allocate_interval_to_buckets(ts - dt, ts, out_tok, origin_6h, step_6h, n_6h, tok_6h)
                                _allocate_interval_to_buckets(ts - dt, ts, out_tok, origin_30m, step_30m, n_30m, tok_30m)
                            if ts is not None and not saw_tc:
                                t_start = ts
            except Exception:
                continue

    def pack(bucket_toks: list[float], origin: float, step_s: float) -> dict:
        pts = []
        tps_vals = []
        tot_tok = 0
        for k, tk in enumerate(bucket_toks):
            t_end = origin + (k + 1) * step_s
            tps = round(tk / step_s, 1)
            tk_int = int(round(tk))
            tot_tok += tk_int
            tps_vals.append(tps)
            pts.append({
                "label": datetime.fromtimestamp(t_end).astimezone().strftime("%H:%M"),
                "tps": tps,
                "tokens": tk_int,
            })
        peak_tps = round(max(tps_vals) if tps_vals else 0.0, 1)
        active_vals = [v for v in tps_vals if v > 0.1]
        avg_tps = round(tot_tok / (len(bucket_toks) * step_s), 1) if bucket_toks else 0.0
        active_avg_tps = round(sum(active_vals) / len(active_vals), 1) if active_vals else 0.0
        return {
            "step_seconds": int(step_s),
            "peak_tps": peak_tps,
            "avg_tps": avg_tps,
            "active_avg_tps": active_avg_tps,
            "total_output_tokens": tot_tok,
            "points": pts,
        }

    return {
        "m30": pack(tok_30m, origin_30m, step_30m),
        "h6": pack(tok_6h, origin_6h, step_6h),
    }


def compute_aggregate_throughput(all_sessions: list, now: float) -> dict:
    """
    Compute true aggregate throughput across ALL active sessions (before UI card truncation):
      1. concurrent_tps:
         - If any sessions are currently running (`is_running`), sum `latest_tps` across all
           running sessions (plus any session finished <=10s ago whose turn overlapped, avoiding
           tool-handoff flicker).
         - Otherwise, if a session finished <=30s ago, sum only sessions whose latest turn
           interval [t_start, t_end] physically overlapped with the most recent turn (zero
           sequential double-counting).
         - Otherwise None (all idle >30s).
      2. wall_60s_tps: true sustained output tokens/sec across all sessions over the last 60s.
    """
    total_out_60s = sum(int(s.get("out_60s") or 0) for s in all_sessions)
    wall_60s_tps = round(total_out_60s / 60.0, 1)

    running_with_tps = [s for s in all_sessions if s["is_running"] and s["latest_tps"] is not None]
    if running_with_tps:
        # Include any just-finished (<=10s) session that was part of the same concurrent burst
        active_set = list(running_with_tps)
        seen_ids = {s["id"] for s in active_set}
        for s in all_sessions:
            if s["id"] in seen_ids or s["latest_tps"] is None:
                continue
            if s["idle_s"] <= 10.0:
                active_set.append(s)
                seen_ids.add(s["id"])
        total_tps = round(sum(s["latest_tps"] for s in active_set), 1)
        return {
            "concurrent_tps": total_tps,
            "concurrent_count": len(active_set),
            "wall_60s_tps": wall_60s_tps,
            "out_60s": total_out_60s,
            "mode": "running",
        }

    # No session currently running: check if a turn just completed within 30s
    recent_settled = [
        s for s in all_sessions
        if s["latest_tps"] is not None and s.get("latest_t_end") is not None and (now - s["latest_t_end"]) <= 30.0
    ]
    if recent_settled:
        anchor = max(recent_settled, key=lambda s: s["latest_t_end"])
        a_start = anchor["latest_t_start"] or anchor["latest_t_end"]
        a_end = anchor["latest_t_end"]
        overlapping = []
        for s in recent_settled:
            s_start = s["latest_t_start"] or s["latest_t_end"]
            s_end = s["latest_t_end"]
            # Two intervals [s_start, s_end] and [a_start, a_end] overlap iff s_start <= a_end and a_start <= s_end
            if s_start <= a_end and a_start <= s_end:
                overlapping.append(s)
        total_tps = round(sum(s["latest_tps"] for s in overlapping), 1)
        return {
            "concurrent_tps": total_tps,
            "concurrent_count": len(overlapping),
            "wall_60s_tps": wall_60s_tps,
            "out_60s": total_out_60s,
            "mode": "recent_overlap",
        }

    return {
        "concurrent_tps": None,
        "concurrent_count": 0,
        "wall_60s_tps": wall_60s_tps,
        "out_60s": total_out_60s,
        "mode": "idle",
    }


def build_live_report(
    window_min: int = 10,
    max_sessions: int = 4,
    force_burn: bool = False,
    menubar_only: bool = False,
) -> dict:
    now = time.time()
    # In menubar-only background mode, only scan files touched in the last 90 seconds!
    cutoff = now - (90.0 if menubar_only else window_min * 60.0)
    hook_map = load_recent_hook_records(cutoff)
    sessions = []

    for surface, brain_dir in AGY_SOURCES:
        if not brain_dir.exists():
            continue
        for fp in glob.glob(str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")):
            try:
                if os.path.getmtime(fp) < cutoff:
                    continue
            except OSError:
                continue
            s = parse_agy_session(fp, surface, hook_map, now)
            if s:
                sessions.append(s)

    if CODEX_SESSIONS.exists():
        for fp in glob.glob(str(CODEX_SESSIONS / "**" / "*.jsonl"), recursive=True):
            try:
                if os.path.getmtime(fp) < cutoff:
                    continue
            except OSError:
                continue
            s = parse_codex_session(fp, now)
            if s:
                sessions.append(s)

    # Running sessions first, then most recently active
    sessions.sort(key=lambda x: (0 if x["is_running"] else 1, -x["mtime"]))

    # Aggregate across ALL active sessions BEFORE truncating to max_sessions UI cards
    running_count = sum(1 for s in sessions if s["is_running"])
    total_active_count = len(sessions)
    agg = compute_aggregate_throughput(sessions, now)
    menubar_tps = round(agg["concurrent_tps"]) if agg["concurrent_tps"] is not None else None

    if menubar_only:
        return {
            "updated_hm": datetime.now().strftime("%H:%M:%S"),
            "window_min": window_min,
            "running_count": running_count,
            "active_count": total_active_count,
            "menubar_tps": menubar_tps,
            "aggregate": agg,
            "timeline": None,
            "quota": None,
            "sessions": [],
        }

    ui_sessions = sessions[:max_sessions]

    quota_fit = None
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import quota_audit as qa
        qrep = qa.analyze_quotas(force=force_burn)
        if qrep.get("available"):
            quota_fit = qrep.get("summary")
    except Exception:
        quota_fit = None

    quota = {
        "agy_official": load_agy_official_quota(now),
        "agy_burn": load_agy_local_burn(now, force=force_burn),
        "codex_limits": load_codex_rate_limits(now),
        "fit": quota_fit,
    }
    timeline = build_timeline_series(now, force=force_burn)

    return {
        "updated_hm": datetime.now().strftime("%H:%M:%S"),
        "window_min": window_min,
        "running_count": running_count,
        "active_count": total_active_count,
        "menubar_tps": menubar_tps,
        "aggregate": agg,
        "timeline": timeline,
        "quota": quota,
        "sessions": ui_sessions,
    }


def main():
    ap = argparse.ArgumentParser(description="Live-only active conversation throughput monitor.")
    ap.add_argument("--window-min", type=int, default=10, help="Active window in minutes (default 10)")
    ap.add_argument("--max-sessions", type=int, default=4)
    ap.add_argument("--no-cache", action="store_true", help="Bypass burn/quota caches")
    ap.add_argument("--menubar-only", action="store_true", help="Ultra-fast mode for closed menu bar (90s scan only)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    report = build_live_report(
        window_min=args.window_min,
        max_sessions=args.max_sessions,
        force_burn=args.no_cache,
        menubar_only=args.menubar_only,
    )
    if args.json:
        json.dump(report, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    else:
        print(
            f"Live Monitor ({report['updated_hm']}) | running={report['running_count']} "
            f"active={report['active_count']} | menubar={report['menubar_tps']} tok/s"
        )
        for s in report["sessions"]:
            st = "RUN " if s["is_running"] else "IDLE"
            tps_s = f"{s['latest_tps']:.1f}" if s["latest_tps"] is not None else "--"
            print(f"  [{st}] [{s['surface']}] {s['model_short']} | {tps_s} tok/s (med {s['session_p50_tps']}) | {s['title']}")


if __name__ == "__main__":
    main()
