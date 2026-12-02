#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_BUNDLE="${HOME}/Applications/AgyMeter.app"
BIN_LINK="${HOME}/.local/bin/agy-meter"
LAUNCH_LABEL="${AGY_METER_LAUNCH_LABEL:-local.agy-meter.menu}"
LAUNCH_PLIST="${HOME}/Library/LaunchAgents/${LAUNCH_LABEL}.plist"
LOG_DIR="${HOME}/.local/state/agy-meter"
CLI_SETTINGS="${HOME}/.gemini/antigravity-cli/settings.json"
HOOKS_FILE="${HOME}/.gemini/config/hooks.json"

chmod +x "${SCRIPT_DIR}/agy-meter" "${SCRIPT_DIR}/active_monitor.py" "${SCRIPT_DIR}/quota_audit.py" "${SCRIPT_DIR}/sync_quota.py" "${SCRIPT_DIR}/transcript_stats.py" \
  "${SCRIPT_DIR}/codex_stats.py" "${SCRIPT_DIR}/benchmark.py" "${SCRIPT_DIR}/hook_recorder.py" "${SCRIPT_DIR}/statusline.py" "${SCRIPT_DIR}/gemini_daily.py"

build_app() {
  if ! command -v swiftc >/dev/null 2>&1; then
    echo "Error: swiftc not found. Install Apple Xcode Command Line Tools first:" >&2
    echo "  xcode-select --install" >&2
    exit 1
  fi

  echo "[1/3] Building self-contained macOS Menu Bar app -> ${APP_BUNDLE}"
  mkdir -p "${APP_BUNDLE}/Contents/MacOS" "${APP_BUNDLE}/Contents/Resources"
  swiftc -O -framework Cocoa "${SCRIPT_DIR}/AgyMeter.swift" -o "${APP_BUNDLE}/Contents/MacOS/AgyMeter"
  cp "${SCRIPT_DIR}/active_monitor.py" "${APP_BUNDLE}/Contents/Resources/active_monitor.py"
  cp "${SCRIPT_DIR}/quota_audit.py" "${APP_BUNDLE}/Contents/Resources/quota_audit.py"
  cp "${SCRIPT_DIR}/sync_quota.py" "${APP_BUNDLE}/Contents/Resources/sync_quota.py"
  chmod +x "${APP_BUNDLE}/Contents/Resources/active_monitor.py" "${APP_BUNDLE}/Contents/Resources/quota_audit.py" "${APP_BUNDLE}/Contents/Resources/sync_quota.py"
  cat > "${APP_BUNDLE}/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>AgyMeter</string>
  <key>CFBundleIdentifier</key>
  <string>local.agy-meter.menu</string>
  <key>CFBundleName</key>
  <string>AgyMeter</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.3.0</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
EOF

  echo "[2/3] Linking CLI entrypoint -> ${BIN_LINK}"
  mkdir -p "$(dirname "${BIN_LINK}")"
  ln -sfn "${SCRIPT_DIR}/agy-meter" "${BIN_LINK}"

  install_launchagent
}

install_launchagent() {
  echo "[3/3] Configuring login auto-start LaunchAgent -> ${LAUNCH_PLIST}"
  mkdir -p "${HOME}/Library/LaunchAgents" "${LOG_DIR}"
  cat > "${LAUNCH_PLIST}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LAUNCH_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${APP_BUNDLE}/Contents/MacOS/AgyMeter</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>LimitLoadToSessionType</key>
  <string>Aqua</string>
  <key>ProcessType</key>
  <string>Interactive</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>10</integer>
  <key>ExitTimeOut</key>
  <integer>10</integer>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/launchd.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/launchd.log</string>
</dict>
</plist>
EOF
  plutil -lint "${LAUNCH_PLIST}" >/dev/null
  local uid
  uid="$(id -u)"
  launchctl bootout "gui/${uid}/${LAUNCH_LABEL}" 2>/dev/null || true
  pkill -f "AgyMeter.app/Contents/MacOS/AgyMeter" 2>/dev/null || true
  sleep 0.2
  launchctl bootstrap "gui/${uid}" "${LAUNCH_PLIST}"
  launchctl enable "gui/${uid}/${LAUNCH_LABEL}" 2>/dev/null || true
  launchctl kickstart -k "gui/${uid}/${LAUNCH_LABEL}" 2>/dev/null || true
}

install_cli_statusline() {
  echo "[Optional] Configuring Antigravity CLI statusLine in ${CLI_SETTINGS}..."
  python3 - <<PY
import json, shutil
from pathlib import Path

p = Path("${CLI_SETTINGS}")
p.parent.mkdir(parents=True, exist_ok=True)
data = {}
if p.exists():
    shutil.copy2(p, str(p) + ".bak-agymeter")
    data = json.loads(p.read_text(encoding="utf-8"))

data["statusLine"] = {
    "type": "command",
    "command": "python3 ${SCRIPT_DIR}/statusline.py",
    "enabled": True,
    "stack_with_default": True,
}
p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
p.chmod(0o600)
print("  -> Updated statusLine (backup saved as settings.json.bak-agymeter)")
PY
}

install_hooks() {
  echo "[Optional] Registering millisecond timing hooks in ${HOOKS_FILE}..."
  python3 - <<PY
import json, shutil
from pathlib import Path

p = Path("${HOOKS_FILE}")
p.parent.mkdir(parents=True, exist_ok=True)
data = {}
if p.exists():
    shutil.copy2(p, str(p) + ".bak-agymeter")
    data = json.loads(p.read_text(encoding="utf-8"))

handler = [{"type": "command", "command": "python3 ${SCRIPT_DIR}/hook_recorder.py", "timeout": 5}]
data["agy-throughput-telemetry"] = {
    "enabled": True,
    "PreInvocation": handler,
    "PostInvocation": handler,
    "Stop": handler,
}
p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("  -> Registered PreInvocation / PostInvocation / Stop telemetry hooks")
PY
}

uninstall_all() {
  echo "Stopping AgyMeter and removing LaunchAgent, app bundle, symlinks & hooks..."
  local uid
  uid="$(id -u)"
  launchctl bootout "gui/${uid}/${LAUNCH_LABEL}" 2>/dev/null || true
  rm -f "${LAUNCH_PLIST}"
  pkill -f "AgyMeter.app/Contents/MacOS/AgyMeter" 2>/dev/null || true
  rm -rf "${APP_BUNDLE}"
  rm -f "${BIN_LINK}"
  python3 - <<PY
import json
from pathlib import Path

cli = Path("${CLI_SETTINGS}")
if cli.exists():
    d = json.loads(cli.read_text(encoding="utf-8"))
    if "statusLine" in d:
        d.pop("statusLine")
        cli.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("  -> Removed statusLine from CLI settings")

hk = Path("${HOOKS_FILE}")
if hk.exists():
    d = json.loads(hk.read_text(encoding="utf-8"))
    if "agy-throughput-telemetry" in d:
        d.pop("agy-throughput-telemetry")
        if d:
            hk.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            hk.unlink()
        print("  -> Removed agy-throughput-telemetry hook")
PY
}

case "${1:-build}" in
  build)
    build_app
    ;;
  install)
    build_app
    install_cli_statusline
    install_hooks
    ;;
  uninstall)
    uninstall_all
    ;;
  *)
    echo "Usage: $0 [build|install|uninstall]"
    exit 1
    ;;
esac
