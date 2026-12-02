#!/usr/bin/env python3
"""
Active Quota Sync for AgyMeter.

Spawns the official `agy` CLI briefly inside a clean PTY so `statusline.py`
updates `~/.gemini/antigravity/telemetry/agy_quota.json` cleanly, then exits.
"""

from __future__ import annotations

import argparse
import os
import pty
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

QUOTA_FILE = Path.home() / ".gemini/antigravity/telemetry/agy_quota.json"


def find_agy_binary() -> str | None:
    candidates = [
        str(Path.home() / ".local/bin/agy"),
        "/opt/homebrew/bin/agy",
        "/usr/local/bin/agy",
        shutil.which("agy") or "",
    ]
    for p in candidates:
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def sync_quota(timeout_s: float = 12.0) -> bool:
    agy_bin = find_agy_binary()
    if not agy_bin:
        sys.stderr.write("agy binary not found\n")
        return False

    t0 = time.time()
    prev_mtime = QUOTA_FILE.stat().st_mtime if QUOTA_FILE.exists() else 0.0

    master, slave = pty.openpty()
    env = dict(os.environ)
    env["TERM"] = "xterm-256color"
    extra_paths = [
        str(Path.home() / ".local/bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ]
    env["PATH"] = ":".join(extra_paths)

    proc = subprocess.Popen(
        [agy_bin],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=env,
        cwd=str(Path.home()),
    )
    os.close(slave)

    synced = False
    try:
        while time.time() - t0 < timeout_s:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    os.read(master, 4096)
                except OSError:
                    break
            if QUOTA_FILE.exists():
                mt = QUOTA_FILE.stat().st_mtime
                if mt > prev_mtime and mt >= t0 - 0.5:
                    synced = True
                    break
            if proc.poll() is not None:
                break
        try:
            os.write(master, b"\x04\x04")
        except OSError:
            pass
        deadline = time.time() + 1.0
        while time.time() < deadline and proc.poll() is None:
            time.sleep(0.05)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except Exception:
                proc.kill()
                try:
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        try:
            os.close(master)
        except OSError:
            pass

    return synced


def main():
    ap = argparse.ArgumentParser(description="Sync official AGY 5h/7d quota via local CLI PTY.")
    ap.add_argument("--timeout", type=float, default=12.0, help="PTY wait timeout in seconds (default 12.0)")
    # Kept for backward CLI compatibility with older callers
    ap.add_argument("--agy-only", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--force", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    ok = sync_quota(timeout_s=args.timeout)
    if ok:
        print("synced")
        sys.exit(0)
    sys.stderr.write("timeout waiting for agy statusLine quota sync\n")
    sys.exit(1)


if __name__ == "__main__":
    main()
