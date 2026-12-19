#!/usr/bin/env bash
# Install OpenCode from the official installer and record install metrics.
set -euo pipefail

ROOT="${GITHUB_WORKSPACE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
OUT="$ROOT/results/opencode"
mkdir -p "$OUT"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

INSTALL_HOME="${RUNNER_TEMP:-/tmp}/opencode-install-home"
rm -rf "$INSTALL_HOME"
mkdir -p "$INSTALL_HOME"
INSTALLER="$TMP/install.sh"
CURL_METRICS="$TMP/curl_metrics.json"
INSTALL_LOG="$OUT/install.log"

T0_NS="$(date +%s%N)"
curl -fsSL https://opencode.ai/install \
  -o "$INSTALLER" \
  -w '{"http_code":%{http_code},"size_download":%{size_download},"time_total":%{time_total},"time_connect":%{time_connect},"time_starttransfer":%{time_starttransfer}}\n' \
  > "$CURL_METRICS"
T1_NS="$(date +%s%N)"

set +e
HOME="$INSTALL_HOME" \
XDG_CONFIG_HOME="$INSTALL_HOME/.config" \
XDG_DATA_HOME="$INSTALL_HOME/.local/share" \
XDG_CACHE_HOME="$INSTALL_HOME/.cache" \
XDG_STATE_HOME="$INSTALL_HOME/.local/state" \
bash "$INSTALLER" --no-modify-path > "$INSTALL_LOG" 2>&1
INSTALL_RC=$?
set -e
T2_NS="$(date +%s%N)"

if [ "$INSTALL_RC" -ne 0 ]; then
  echo "OpenCode installer failed with exit code $INSTALL_RC" >&2
  tail -n 40 "$INSTALL_LOG" >&2 || true
  exit "$INSTALL_RC"
fi

BIN="$INSTALL_HOME/.opencode/bin/opencode"
if [ ! -x "$BIN" ]; then
  FOUND="$(find "$INSTALL_HOME" -type f -name opencode -perm -u+x 2>/dev/null | head -n 1 || true)"
  if [ -n "$FOUND" ]; then
    BIN="$FOUND"
  else
    echo "OpenCode binary not found under $INSTALL_HOME" >&2
    tail -n 40 "$INSTALL_LOG" >&2 || true
    exit 1
  fi
fi

REAL_BIN="$(readlink -f "$BIN")"
SIZE_BYTES="$(stat -c %s "$REAL_BIN")"
SHA256="$(sha256sum "$REAL_BIN" | awk '{print $1}')"
VERSION_RAW="$(HOME="$INSTALL_HOME" XDG_CONFIG_HOME="$INSTALL_HOME/.config" XDG_DATA_HOME="$INSTALL_HOME/.local/share" XDG_CACHE_HOME="$INSTALL_HOME/.cache" XDG_STATE_HOME="$INSTALL_HOME/.local/state" "$BIN" --version 2>&1 | head -n 1)"

export OUT INSTALL_LOG CURL_METRICS BIN REAL_BIN SIZE_BYTES SHA256 VERSION_RAW INSTALL_HOME T0_NS T1_NS T2_NS

python3 - <<'PY'
import json
import os
import platform
import re
import time
from pathlib import Path

out = Path(os.environ["OUT"])
curl = json.loads(Path(os.environ["CURL_METRICS"]).read_text())
t0 = int(os.environ["T0_NS"])
t1 = int(os.environ["T1_NS"])
t2 = int(os.environ["T2_NS"])
version_raw = os.environ["VERSION_RAW"].strip()
match = re.search(r"v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)", version_raw)
log_text = Path(os.environ["INSTALL_LOG"]).read_text(errors="replace")
# Installer progress bars and ANSI art would bloat install.json; keep readable tail lines.
ansi = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
clean_text = ansi.sub("", log_text.replace("\r", "\n"))
log_lines = []
for raw_line in clean_text.splitlines():
    line = raw_line.strip()
    if not line:
        continue
    if re.fullmatch(r"[#=.> -]*\d+(?:\.\d+)?%", line):
        continue
    if len(line) > 240:
        line = line[:237] + "..."
    log_lines.append(line)
install = {
    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "platform": {
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    },
    "installer": {
        "url": "https://opencode.ai/install",
        "http_code": curl.get("http_code"),
        "script_bytes": curl.get("size_download"),
        "download_seconds": round(float(curl.get("time_total", 0)), 6),
        "download_ms": round(float(curl.get("time_total", 0)) * 1000, 2),
        "connect_ms": round(float(curl.get("time_connect", 0)) * 1000, 2),
        "starttransfer_ms": round(float(curl.get("time_starttransfer", 0)) * 1000, 2),
    },
    "download_wall_ms": round((t1 - t0) / 1e6, 2),
    "install_exec_ms": round((t2 - t1) / 1e6, 2),
    "install_exec_seconds": round((t2 - t1) / 1e9, 4),
    "total_ms": round((t2 - t0) / 1e6, 2),
    "total_seconds": round((t2 - t0) / 1e9, 4),
    "binary_path": os.environ["BIN"],
    "binary_realpath": os.environ["REAL_BIN"],
    "binary_bytes": int(os.environ["SIZE_BYTES"]),
    "binary_mb": round(int(os.environ["SIZE_BYTES"]) / (1024 * 1024), 3),
    "sha256": os.environ["SHA256"],
    "version_raw": version_raw,
    "version": match.group(1) if match else version_raw,
    "install_home": os.environ["INSTALL_HOME"],
    "installer_log_bytes": len(log_text.encode()),
    "installer_log_tail": log_lines[-16:],
}
(out / "install.json").write_text(json.dumps(install, indent=2) + "\n")
print(f"installed OpenCode {install['version']} -> {install['binary_path']}")
print(f"download {install['download_wall_ms']} ms, exec {install['install_exec_ms']} ms, size {install['binary_mb']} MB")
PY

if [ -n "${GITHUB_ENV:-}" ]; then
  echo "OPENCODE_BIN=$BIN" >> "$GITHUB_ENV"
fi
echo "OPENCODE_BIN=$BIN"
