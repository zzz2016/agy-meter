# agy-meter

**Zero-dependency native macOS menu bar app & CLI token throughput, quota, and anti-nerf monitor for Google Antigravity (`agy`) and OpenAI Codex.**

Compiles natively on macOS in ~2 seconds using Apple's built-in `swiftc` (`Cocoa`) + stock Python 3.9+ standard library. No Electron, no Homebrew packages, no third-party dependencies, no Gatekeeper quarantine, and **~0.0% idle CPU**.

> 中文简介：`agy-meter` 是一个零外部依赖的原生 macOS 菜单栏状态监控 + CLI 分析工具，面向 Google Antigravity（App + CLI）与本地 Codex 会话：实时显示吞吐速度（tok/s）、`30m / 6h / 7d` Token 时间维度图表、官方 5h/7d 配额余量与重置倒计时，并通过 `quota-fit` 反向估算订阅真实 100% 额度与隐形降额漂移。

---

## Preview

| Dark Mode | Light Mode |
| :---: | :---: |
| ![AgyMeter Dark Mode](docs/preview-dark.png) | ![AgyMeter Light Mode](docs/preview-light.png) |

---

## Features

- **Zero-CPU Native Menu Bar Indicator** — Renders a crisp `46×22` Cocoa template `NSImage` (avoiding AppKit multi-display `NSStatusItem` subview redraw loops) backed by a 90-second `--menubar-only` fast scan path (`~0.0%` idle CPU).
- **Interactive Token Timeline (`30m | 6h | 7d`)** — Switch between 30-minute per-minute burst throughput, 6-hour 10-minute averages, and 7-day daily token breakdown (`uncached input`, `cache read`, `output`, `turns`) with exact proportional interval attribution.
- **Live Concurrent & Wall-60s Throughput** — Sums overlapping concurrent turns across active AGY App, AGY CLI, and Codex sessions without double-counting sequential turns, alongside `wall 60s` sustained output rate.
- **Official Quota + Codex Rate Limits** — Displays local AGY `5h` / `7d` quotas (`Gemini Pro` & `Gemini Flash`) with one-click PTY sync, plus observed Codex `5h` / `7d` limits.
- **Anti-Nerf `quota-fit` Audit** — Tracks how many output/total tokens & API-equivalent USD correspond to each percentage point consumed across 5h/7d windows, flags unexpected entitlement drift (`Est 100%` baseline vs current window), and breaks down daily Gemini usage.
- **100% Local & Private** — Reads only your local `~/.gemini/antigravity` and `~/.codex` transcripts/telemetry files. Zero analytics, zero external telemetry servers.
- **Build From Source = Zero Gatekeeper Friction** — Compiles locally on Apple Silicon (`arm64`) or Intel (`x86_64`) via `swiftc -O -framework Cocoa`.

---

## Requirements

- **macOS** 12+ (Apple Silicon or Intel)
- **Xcode Command Line Tools** (`swiftc`):
  ```bash
  xcode-select --install
  ```
- **Python 3.9+** (works out of the box with macOS `/usr/bin/python3`)

---

## Quick Start

```bash
git clone https://github.com/zzz2016/agy-meter.git
cd agy-meter

# 1. Build ~/Applications/AgyMeter.app, link ~/.local/bin/agy-meter, and start Login LaunchAgent
./install.sh build
```

Optional: also configure Antigravity CLI `statusLine` and millisecond timing hooks (`PreInvocation` / `PostInvocation` / `Stop`):

```bash
./install.sh install
```

To completely remove the app bundle, LaunchAgent, CLI symlink, statusLine, and hooks:

```bash
./install.sh uninstall
```

---

## CLI Reference

Make sure `~/.local/bin` is in your `PATH`:

| Command | Description |
| :--- | :--- |
| `agy-meter live` | Show currently active AGY App/CLI and Codex conversations (`--json`, `--window-min N`) |
| `agy-meter daily` | Show local-timezone daily Gemini token breakdown across sessions |
| `agy-meter quota-fit` | Reverse-estimate 100% subscription capacity & check for silent quota nerfs |
| `agy-meter stats` | Historical AGY App + CLI throughput percentiles and cache hit rates |
| `agy-meter codex` | Full-corpus local Codex throughput + TTFT vs true Decode TPS decomposition |
| `agy-meter bench` | Calibrated stream-json decode throughput benchmark |
| `agy-meter sync` | Refresh official AGY 5h/7d quotas via a brief local CLI PTY |
| `agy-meter open` | Launch or restart `~/Applications/AgyMeter.app` |
| `agy-meter doctor` | Verify binary, bundled scripts, Python 3.9 compatibility, and LaunchAgent status |

---

## Customization & Architecture

| File | Role |
| :--- | :--- |
| [`AgyMeter.swift`](AgyMeter.swift) | Native macOS menu bar status item, template image renderer, popover UI, and Dark/Light snapshot generator (`--snapshot`) |
| [`active_monitor.py`](active_monitor.py) | Fast live scanner, proportional timeline aggregator, and quota/burn JSON payload builder |
| [`quota_audit.py`](quota_audit.py) | Reverse quota estimation (`Est 100%`), API-equivalent cost weighting, and nerf drift detector |
| [`sync_quota.py`](sync_quota.py) | Clean PTY wrapper that asks `agy` `statusLine` to refresh `agy_quota.json` on demand |
| [`gemini_daily.py`](gemini_daily.py) | Daily local-timezone token aggregator for Gemini models |
| [`transcript_stats.py`](transcript_stats.py) | Historical AGY App + CLI transcript analyzer |
| [`codex_stats.py`](codex_stats.py) | Local Codex JSONL rollout analyzer (TTFT vs Decode TPS) |
| [`benchmark.py`](benchmark.py) | Calibrated AGY `stream-json` decode benchmark |
| [`statusline.py`](statusline.py) & [`hook_recorder.py`](hook_recorder.py) | Optional Antigravity CLI `statusLine` and millisecond invocation telemetry hooks |

All source files live cleanly in one folder with zero build systems—modify `AgyMeter.swift` or any Python module and re-run `./install.sh build` (~2 seconds).

Run the test suite with either `python3` or stock macOS Python 3.9:

```bash
python3 tests/test_smoke.py
/usr/bin/python3 tests/test_smoke.py
```

---

## License

[MIT](LICENSE)
