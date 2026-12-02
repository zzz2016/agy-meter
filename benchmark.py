#!/usr/bin/env python3
"""
Ground-Truth AGY Model Throughput Benchmark via `agy --output-format stream-json`.

Unlike naive wall-clock estimates from transcript.jsonl (which mix prefill, thinking, and
1-second timestamp quantization), stream-json exposes:
  - Per-chunk `text_delta` arrival timestamps (millisecond precision via perf_counter)
  - Runtime-reported `duration_seconds` (microsecond precision)
  - Exact `usage.output_tokens`, `usage.thinking_tokens`, `usage.input_tokens`, `usage.cache_read_tokens`

Also cross-checks the saved `transcript.jsonl` to independently verify token counts.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BENCH_LOG = Path.home() / ".gemini/antigravity/telemetry/benchmarks.jsonl"

DEFAULT_PROMPT = (
    "Output ONLY 120 words of plain English technical prose explaining how KV cache "
    "reduces autoregressive Transformer decode complexity from O(N^2) to O(N) while "
    "shifting the bottleneck toward memory bandwidth. Do not call any tools, do not "
    "write meta-commentary or headers."
)


def run_single_benchmark(model: str, prompt: str, timeout: int = 120) -> dict:
    cmd = [
        "agy",
        "--model", model,
        "--output-format", "stream-json",
        "--disable-slash-commands",
        f"-p={prompt}",
    ]
    t_proc_start = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    conv_id = None
    t_user_done = None
    t_first_delta = None
    t_last_delta = None
    delta_count = 0
    done_step = None
    actual_model = model

    try:
        for raw_line in proc.stdout:
            now = time.perf_counter()
            line = raw_line.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                continue

            etype = evt.get("event")
            if etype == "init":
                conv_id = evt.get("conversation_id")
                init_obj = evt.get("init") or {}
                if init_obj.get("model"):
                    actual_model = init_obj["model"]
            elif etype == "step_update":
                su = evt.get("step_update") or {}
                stype = su.get("step_type")
                state = su.get("state")
                if stype == "user_input" and state == "DONE":
                    t_user_done = now
                elif stype == "agent_response":
                    if su.get("text_delta"):
                        if t_first_delta is None:
                            t_first_delta = now
                        t_last_delta = now
                        delta_count += 1
                    if state == "DONE":
                        done_step = su
                        if t_last_delta is None:
                            t_last_delta = now
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError(f"Benchmark timed out after {timeout}s for model {model}")

    stderr_txt = proc.stderr.read().strip()
    if proc.returncode != 0 or not done_step:
        raise RuntimeError(f"agy exited with code {proc.returncode}: {stderr_txt[:300]}")

    usage = done_step.get("usage") or {}
    duration_s = float(done_step.get("duration_seconds") or 0.0)
    input_tokens = int(usage.get("input_tokens") or 0)
    cache_read_tokens = int(usage.get("cache_read_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    thinking_tokens = int(usage.get("thinking_tokens") or 0)
    visible_tokens = max(0, output_tokens - thinking_tokens)

    t_req_start = t_user_done if t_user_done is not None else t_proc_start
    ttft_visible_s = (t_first_delta - t_req_start) if t_first_delta is not None else duration_s
    visible_stream_s = (
        (t_last_delta - t_first_delta)
        if (t_first_delta is not None and t_last_delta is not None and t_last_delta > t_first_delta)
        else 0.0
    )

    e2e_tps = (output_tokens / duration_s) if duration_s > 0 else 0.0
    visible_decode_tps = (visible_tokens / visible_stream_s) if (visible_stream_s > 0.05 and visible_tokens > 0) else 0.0

    # Independent cross-check against saved transcript.jsonl
    transcript_verified = False
    transcript_out_tokens = None
    if conv_id:
        matches = glob.glob(str(Path.home() / f".gemini/*/brain/{conv_id}/.system_generated/logs/transcript.jsonl"))
        if matches:
            try:
                with open(matches[0], "r", encoding="utf-8") as f:
                    for l in f:
                        o = json.loads(l)
                        if o.get("type") == "PLANNER_RESPONSE":
                            transcript_out_tokens = int(o.get("output_tokens") or 0)
                            transcript_verified = (transcript_out_tokens == output_tokens)
            except Exception:
                pass

    result = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "conversation_id": conv_id,
        "model": actual_model,
        "duration_seconds": round(duration_s, 3),
        "ttft_visible_s": round(ttft_visible_s, 3),
        "visible_stream_s": round(visible_stream_s, 3),
        "delta_chunks": delta_count,
        "input_tokens": input_tokens,
        "cache_read_tokens": cache_read_tokens,
        "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "visible_tokens": visible_tokens,
        "e2e_tps": round(e2e_tps, 1),
        "visible_decode_tps": round(visible_decode_tps, 1),
        "transcript_verified": transcript_verified,
        "transcript_output_tokens": transcript_out_tokens,
    }

    BENCH_LOG.parent.mkdir(parents=True, exist_ok=True)
    with BENCH_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")

    return result


def main():
    ap = argparse.ArgumentParser(description="Calibrated AGY true-decode throughput benchmark.")
    ap.add_argument(
        "--models",
        default="gemini-4-neon-low",
        help="Comma-separated model IDs (e.g. gemini-4-neon-low,gemini-4-neon-high)",
    )
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    results = []
    for m in models:
        if not args.json:
            print(f"Benchmarking {m} via stream-json...", flush=True)
        res = run_single_benchmark(m, args.prompt)
        results.append(res)
        if not args.json:
            v_ok = "VERIFIED" if res["transcript_verified"] else "UNVERIFIED"
            print(
                f"  -> {res['model']}: Visible Decode = {res['visible_decode_tps']:.1f} tok/s "
                f"({res['visible_tokens']} vis tok in {res['visible_stream_s']:.2f}s) | "
                f"E2E = {res['e2e_tps']:.1f} tok/s ({res['output_tokens']} total tok, "
                f"{res['thinking_tokens']} think tok in {res['duration_seconds']:.2f}s) | "
                f"TTFT(vis) = {res['ttft_visible_s']:.2f}s | transcript={v_ok}"
            )

    if args.json:
        json.dump(results, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()
