#!/usr/bin/env python3
"""
Smoke, math, Python 3.9 compatibility, and sanitization leak-check tests for agy-meter.
Run with either `python3 tests/test_smoke.py` or stock `/usr/bin/python3 tests/test_smoke.py`.
"""

from __future__ import annotations

import os
import py_compile
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import active_monitor  # noqa: E402


class AgyMeterSmokeTests(unittest.TestCase):
    def test_all_python_files_compile(self) -> None:
        py_files = sorted(ROOT.glob("*.py")) + sorted((ROOT / "tests").glob("*.py"))
        self.assertGreaterEqual(len(py_files), 8)
        for path in py_files:
            py_compile.compile(str(path), doraise=True)

    def test_allocate_interval_to_buckets_conservation(self) -> None:
        origin = 1000.0
        step_s = 60.0
        n_buckets = 10
        buckets = [0.0] * n_buckets
        tokens = 900
        # Interval spanning 3 buckets cleanly (1030 -> 1150, duration = 120s)
        active_monitor._allocate_interval_to_buckets(
            t_start=1030.0,
            t_end=1150.0,
            tokens=tokens,
            origin=origin,
            step_s=step_s,
            n_buckets=n_buckets,
            bucket_tokens=buckets,
        )
        self.assertAlmostEqual(sum(buckets), float(tokens), places=6)
        self.assertAlmostEqual(buckets[0], 225.0, places=6)
        self.assertAlmostEqual(buckets[1], 450.0, places=6)
        self.assertAlmostEqual(buckets[2], 225.0, places=6)

    def test_compute_aggregate_throughput_cases(self) -> None:
        now = 2000.0
        # 1. Empty corpus
        empty = active_monitor.compute_aggregate_throughput([], now)
        self.assertIsNone(empty["concurrent_tps"])
        self.assertEqual(empty["concurrent_count"], 0)
        self.assertEqual(empty["wall_60s_tps"], 0.0)
        self.assertEqual(empty["mode"], "idle")

        # 2. Two concurrent running sessions -> sums TPS
        running_sessions = [
            {
                "id": "s1",
                "is_running": True,
                "idle_s": 0.0,
                "latest_tps": 80.5,
                "out_60s": 1200,
                "latest_t_start": now - 10.0,
                "latest_t_end": now - 1.0,
            },
            {
                "id": "s2",
                "is_running": True,
                "idle_s": 0.0,
                "latest_tps": 60.2,
                "out_60s": 1800,
                "latest_t_start": now - 8.0,
                "latest_t_end": now - 0.5,
            },
        ]
        agg_run = active_monitor.compute_aggregate_throughput(running_sessions, now)
        self.assertEqual(agg_run["mode"], "running")
        self.assertEqual(agg_run["concurrent_count"], 2)
        self.assertAlmostEqual(agg_run["concurrent_tps"], 140.7, places=1)
        self.assertAlmostEqual(agg_run["wall_60s_tps"], 50.0, places=1)

        # 3. Recently finished non-overlapping sequential sessions -> counts only anchor
        seq_sessions = [
            {
                "id": "old",
                "is_running": False,
                "idle_s": 20.0,
                "latest_tps": 70.0,
                "out_60s": 600,
                "latest_t_start": now - 28.0,
                "latest_t_end": now - 20.0,
            },
            {
                "id": "latest",
                "is_running": False,
                "idle_s": 5.0,
                "latest_tps": 90.0,
                "out_60s": 1200,
                "latest_t_start": now - 12.0,
                "latest_t_end": now - 5.0,
            },
        ]
        agg_recent = active_monitor.compute_aggregate_throughput(seq_sessions, now)
        self.assertEqual(agg_recent["mode"], "recent_overlap")
        self.assertEqual(agg_recent["concurrent_count"], 1)
        self.assertAlmostEqual(agg_recent["concurrent_tps"], 90.0, places=1)

        # 4. Old idle session (>30s) -> concurrent_tps is None, wall_60s_tps preserved
        stale_sessions = [
            {
                "id": "stale",
                "is_running": False,
                "idle_s": 45.0,
                "latest_tps": 50.0,
                "out_60s": 300,
                "latest_t_start": now - 55.0,
                "latest_t_end": now - 45.0,
            },
        ]
        agg_idle = active_monitor.compute_aggregate_throughput(stale_sessions, now)
        self.assertEqual(agg_idle["mode"], "idle")
        self.assertIsNone(agg_idle["concurrent_tps"])
        self.assertAlmostEqual(agg_idle["wall_60s_tps"], 5.0, places=1)

    def test_no_hardcoded_machine_paths_or_ips(self) -> None:
        # Ensure source files stay portable across macOS machines (no /Users/<name> or private CGNAT IPs)
        forbidden = re.compile(
            r"/Users/[A-Za-z0-9_.-]+|Python\.framework|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\."
        )
        scan_files = (
            list(ROOT.glob("*.py"))
            + list(ROOT.glob("*.swift"))
            + list(ROOT.glob("*.sh"))
            + [ROOT / "agy-meter", ROOT / "README.md", ROOT / "LICENSE"]
        )
        for path in scan_files:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            m = forbidden.search(text)
            self.assertIsNone(m, f"Non-portable or private reference {m.group(0)!r} found in {path.name}" if m else "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
