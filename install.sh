#!/usr/bin/env bash
set -Eeuo pipefail

readonly WALLPAPER_ID="de.unkn0wn.htmlwallpaper"
readonly WALLPAPER_VERSION="${HTML_WALLPAPER_VERSION:-v2.5}"
readonly WALLPAPER_URL="https://github.com/MarcelRichter-GitHub/HTMLWallpaper/releases/download/${WALLPAPER_VERSION}/${WALLPAPER_ID}.zip"
readonly SERVICE_NAME="daylight-wallpaper.service"
readonly PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
readonly SERVER_CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/daylight-wallpaper"
readonly SERVER_CONFIG_FILE="$SERVER_CONFIG_DIR/server.json"

install_system_packages=true
requested_port="${DAYLIGHT_PORT:-}"
while (($#)); do
  case "$1" in
    --skip-system-packages)
      install_system_packages=false
      ;;
    --port)
      (($# >= 2)) || { printf 'Error: --port requires a number.\n' >&2; exit 2; }
      requested_port="$2"
      shift
      ;;
    --help|-h)
      cat <<'HELP'
Usage: ./install.sh [--skip-system-packages] [--port PORT]

Installs the KDE HTML Wallpaper package and required system tools, then
installs, enables, and starts the Daylight user service. When run in a
terminal, asks which TCP port to use; the default is 8080.

The server uses Python's standard library. The desktop app uses PySide6.
Use --skip-system-packages if Python, PySide6, curl, KDE Plasma, and Qt
WebEngine are already installed. Set DAYLIGHT_PORT or pass --port PORT for
unattended setup.

Set HTML_WALLPAPER_VERSION to select another upstream release (default: v2.5).
HELP
      exit 0
      ;;
    *)
      printf 'Unknown option: %s\n' "$1" >&2
      exit 2
      ;;
  esac
  shift
done

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

install_packages() {
  local os_id="$1"
  local -a packages
  case "$os_id" in
    openmandriva)
      packages=(python3 pyside6-core pyside6-gui pyside6-network pyside6-widgets kf6-kpackage curl plasma-workspace qt6-qtwebengine)
      command -v dnf >/dev/null 2>&1 || die "dnf is required to install OpenMandriva dependencies."
      sudo dnf install -y "${packages[@]}"
      ;;
    fedora|rhel|centos|rocky|almalinux)
      packages=(python3 python3-pyside6 kf6-kpackage curl plasma-workspace qt6-qtwebengine)
      command -v dnf >/dev/null 2>&1 || die "dnf is required to install Fedora/RHEL dependencies."
      sudo dnf install -y "${packages[@]}"
      ;;
    debian|ubuntu|linuxmint|pop)
      packages=(
        python3
        python3-pyside6.qtcore
        python3-pyside6.qtgui
        python3-pyside6.qtnetwork
        python3-pyside6.qtwidgets
        kpackagetool6
        curl
        plasma-workspace
        qml6-module-qtwebengine
      )
      command -v apt-get >/dev/null 2>&1 || die "apt-get is required to install Debian/Ubuntu dependencies."
      sudo apt-get update
      sudo apt-get install -y "${packages[@]}"
      ;;
    arch|manjaro|endeavouros)
      packages=(python pyside6 kpackage curl plasma-workspace qt6-webengine)
      command -v pacman >/dev/null 2>&1 || die "pacman is required to install Arch dependencies."
      sudo pacman -S --needed --noconfirm "${packages[@]}"
      ;;
    opensuse*|sles)
      packages=(python3 python3-pyside6 curl plasma6-workspace qt6-webengine)
      command -v zypper >/dev/null 2>&1 || die "zypper is required to install openSUSE dependencies."
      sudo zypper --non-interactive install "${packages[@]}"
      ;;
    *)
      die "Unsupported Linux distribution '$os_id'. Install Python 3, PySide6, curl, Plasma 6, Qt WebEngine, and kpackagetool6, then rerun with --skip-system-packages."
      ;;
  esac
}

if [[ "$install_system_packages" == true ]]; then
  [[ -r /etc/os-release ]] || die "Cannot identify this Linux distribution (/etc/os-release is missing)."
  # shellcheck disable=SC1091
  source /etc/os-release
  install_packages "${ID:-unknown}"
fi

PYTHON_BIN="$(command -v python3 || command -v python || true)"
[[ -n "$PYTHON_BIN" ]] || die "Python 3 is required."
command -v curl >/dev/null 2>&1 || die "curl is required."
command -v kpackagetool6 >/dev/null 2>&1 || die "kpackagetool6 is required (install KDE Plasma 6)."
command -v systemctl >/dev/null 2>&1 || die "systemctl is required."

"$PYTHON_BIN" -c 'import html.parser, http.server, json, urllib.request' \
  || die "Python standard-library dependencies are unavailable."
"$PYTHON_BIN" -c 'from PySide6.QtWidgets import QApplication' \
  || die "PySide6 is required for the Daylight desktop app. Install the system PySide6 package or rerun without --skip-system-packages."
"$PYTHON_BIN" -m py_compile "$PROJECT_DIR/server.py" \
  || die "The wallpaper server failed its Python syntax check."
"$PYTHON_BIN" -m py_compile "$PROJECT_DIR/daylight_app.py" \
  || die "The Daylight desktop app failed its Python syntax check."
"$PYTHON_BIN" -m py_compile "$PROJECT_DIR/setup_settings.py" \
  || die "The Daylight settings setup script failed its Python syntax check."

saved_port="$("$PYTHON_BIN" - "$SERVER_CONFIG_FILE" <<'PY'
import json
import sys
from pathlib import Path

try:
    config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    port = config["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError
except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
    port = 8080
print(port)
PY
)"
if [[ -z "$requested_port" && -t 0 ]]; then
  read -r -p "TCP port for Daylight [$saved_port]: " requested_port
  requested_port="${requested_port:-$saved_port}"
fi
requested_port="${requested_port:-$saved_port}"
if ! port="$("$PYTHON_BIN" - "$requested_port" <<'PY'
import sys

try:
    port = int(sys.argv[1])
except ValueError:
    raise SystemExit(1)
if not 1024 <= port <= 65535:
    raise SystemExit(1)
print(port)
PY
)"; then
  die "Choose a whole TCP port between 1024 and 65535."
fi
readonly SERVICE_URL="http://127.0.0.1:$port/api/settings"

temporary_dir="$(mktemp -d)"
service_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
applications_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$service_dir"
mkdir -p "$applications_dir"
mkdir -p "$SERVER_CONFIG_DIR"
service_tmp="$(mktemp "$service_dir/.daylight-wallpaper.service.XXXXXX")"
cleanup() {
  rm -rf -- "$temporary_dir"
  rm -f -- "$service_tmp"
}
trap cleanup EXIT

printf 'Downloading KDE HTML Wallpaper %s...\n' "$WALLPAPER_VERSION"
curl --fail --location --silent --show-error --retry 3 \
  "$WALLPAPER_URL" --output "$temporary_dir/${WALLPAPER_ID}.zip"

if kpackagetool6 --type Plasma/Wallpaper --list | grep -Fxq "$WALLPAPER_ID"; then
  kpackagetool6 --type Plasma/Wallpaper --upgrade "$temporary_dir/${WALLPAPER_ID}.zip"
else
  kpackagetool6 --type Plasma/Wallpaper --install "$temporary_dir/${WALLPAPER_ID}.zip"
fi

"$PYTHON_BIN" - "$SERVER_CONFIG_FILE" "$port" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

config_path = Path(sys.argv[1])
config_path.parent.mkdir(parents=True, exist_ok=True)
payload = json.dumps({"port": int(sys.argv[2])}, indent=2) + "\n"
temporary_path = None
try:
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=config_path.parent, delete=False) as temporary:
        temporary.write(payload)
        temporary_path = temporary.name
    os.replace(temporary_path, config_path)
finally:
    if temporary_path and os.path.exists(temporary_path):
        os.unlink(temporary_path)
PY

"$PYTHON_BIN" "$PROJECT_DIR/setup_settings.py" --defaults \
  || die "Could not prepare Daylight settings."

systemd_quote() {
  "$PYTHON_BIN" - "$1" <<'PY'
import sys

value = sys.argv[1].replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
print(f'"{value}"')
PY
}

cat >"$service_tmp" <<UNIT
[Unit]
Description=Daylight desktop wallpaper web server
After=network.target

[Service]
Type=simple
Environment=XDG_CONFIG_HOME=$(systemd_quote "${XDG_CONFIG_HOME:-$HOME/.config}")
WorkingDirectory=$PROJECT_DIR
ExecStart=$(systemd_quote "$PYTHON_BIN") $(systemd_quote "$PROJECT_DIR/server.py")
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
UNIT

chmod 0644 "$service_tmp"
mv -f -- "$service_tmp" "$service_dir/$SERVICE_NAME"
desktop_entry="$applications_dir/daylight-settings.desktop"
"$PYTHON_BIN" - "$desktop_entry" "$PYTHON_BIN" "$PROJECT_DIR/daylight_app.py" <<'PY'
import sys
from pathlib import Path

def quote_exec_argument(value):
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$").replace("%", "%%")
    return f'"{escaped}"'

destination = Path(sys.argv[1])
command = " ".join(quote_exec_argument(argument) for argument in sys.argv[2:])
entry = f"""[Desktop Entry]
Type=Application
Name=Daylight Settings
Comment=Configure the Daylight wallpaper and browse its news feeds
Exec={command}
TryExec={sys.argv[2]}
Icon=preferences-system
Terminal=false
Categories=System;
StartupNotify=true
"""
destination.write_text(entry, encoding="utf-8")
destination.chmod(0o644)
PY
systemctl --user daemon-reload
systemctl --user enable --now "$SERVICE_NAME"
systemctl --user restart "$SERVICE_NAME"

"$PYTHON_BIN" - "$SERVICE_URL" "$SERVICE_NAME" <<'PY'
import json
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

url, service_name = sys.argv[1:]
for attempt in range(20):
    try:
        with urlopen(url, timeout=2) as response:
            settings = json.load(response)
        if not isinstance(settings, dict):
            raise RuntimeError("The settings endpoint returned invalid data.")
        break
    except (OSError, URLError):
        if attempt == 19:
            subprocess.run(["systemctl", "--user", "status", "--no-pager", service_name], check=False)
            raise SystemExit("The Daylight service did not become ready.")
        time.sleep(1)
else:
    raise SystemExit("The Daylight service did not become ready.")
PY

printf '\nDaylight is installed and running at http://127.0.0.1:%s/\n' "$port"
printf 'Wallpaper settings: http://127.0.0.1:%s/settings.html\n' "$port"
printf 'Desktop app: Daylight Settings (System application menu)\n'
printf 'In KDE System Settings, select the HTML Wallpaper plugin and set its URL to http://127.0.0.1:%s/.\n' "$port"
