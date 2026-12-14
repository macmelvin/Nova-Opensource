#!/bin/bash
# Installs NOVA into Applications and opens it. Your data (Library/Application Support/NOVA) is never touched.
# The NOVA_* variables are for testing into another folder; a normal double-click sets none of them.
cd "$(dirname "$0")" || exit 1
SRC="$PWD/NOVA.app"
FOLDER="${NOVA_INSTALL_DEST:-/Applications}"
PORT="${NOVA_PORT:-8830}"
LOG="$HOME/Library/Logs/NOVA-install.log"

note() { mkdir -p "$HOME/Library/Logs" 2>/dev/null; echo "$(date '+%Y-%m-%d %H:%M:%S') $1" >>"$LOG" 2>/dev/null; }
fail() {
  echo
  echo "NOVA was NOT installed: $1"
  echo "What to do: $2"
  echo "Your data has not been changed. This message is also saved in Library/Logs/NOVA-install.log."
  note "FAILED: $1"
  exit 1
}

echo "Checking..."
[ -d "$SRC" ] || fail "NOVA.app is not next to this installer." \
  "Open the NOVA disk image again and double-click Install NOVA.command inside it."
[ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] || fail "This Mac does not have an Apple chip." \
  "This build of NOVA only runs on Apple Silicon Macs."
MACOS="$(sw_vers -productVersion)"
[ "${MACOS%%.*}" -ge 14 ] || fail "This Mac has macOS $MACOS; NOVA needs macOS 14 or newer." \
  "Update macOS in System Settings, then run this again."
codesign --verify --deep --strict "$SRC" >/dev/null 2>&1 || fail "The copy of NOVA on this disk image is damaged." \
  "Delete the .dmg file and get a fresh copy."
[ -d "$FOLDER" ] && [ -w "$FOLDER" ] || fail "Your account cannot write to $FOLDER." \
  "Sign in with an administrator account and run this again."
FOLDER="$(cd "$FOLDER" && pwd -P)"
DEST="$FOLDER/NOVA.app"

# Everything that runs out of the installed copy: the app, its Python program and its AI engine.
app_pids() { ps -axo pid=,comm= | awk -v p="$DEST/Contents/MacOS/" '{ id=$1; sub(/^ *[0-9]+ +/, ""); if (index($0, p) == 1) print id }'; }
all_pids() {
  { ps -axo pid=,comm= | awk -v p="$DEST/" '{ id=$1; sub(/^ *[0-9]+ +/, ""); if (index($0, p) == 1) print id }'
    lsof -a -d cwd -u "$(id -u)" -Fpn 2>/dev/null |
      awk -v p="$DEST/" '/^p/ { id=substr($0, 2) } /^n/ { if (index(substr($0, 2), p) == 1) print id }'
  } | sort -u
}
gone() { for _ in $(seq 1 "$1"); do [ -z "$(all_pids)" ] && return 0; sleep 1; done; return 1; }

if [ -n "$(all_pids)" ]; then
  echo "Closing the NOVA that is running..."
  for id in $(app_pids); do kill "$id" 2>/dev/null; done  # NOVA treats this like Quit
  if ! gone 30; then
    for id in $(all_pids); do kill "$id" 2>/dev/null; done
    gone 10 || fail "The old NOVA would not close." "Restart your Mac, then run this installer again."
  fi
fi
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  fail "Another copy of NOVA (or another program) is still using NOVA's port $PORT." \
    "Quit every NOVA from the Dock, or restart your Mac, then run this installer again."
fi

echo "Installing NOVA..."
NEW="$FOLDER/.NOVA-installing.app"
OLD="$FOLDER/.NOVA-previous.app"
# If an earlier run was interrupted between the two moves, put the old NOVA back first.
if [ ! -e "$DEST" ] && [ -d "$OLD" ]; then mv "$OLD" "$DEST"; fi
rm -rf "$NEW" "$OLD"
trap 'rm -rf "$NEW"' EXIT
ditto "$SRC" "$NEW" && codesign --verify --deep --strict "$NEW" >/dev/null 2>&1 ||
  fail "NOVA could not be copied completely." "Free some disk space, then run this installer again."
if [ -e "$DEST" ]; then
  mv "$DEST" "$OLD" || fail "macOS would not let the old NOVA be replaced." \
    "Quit NOVA, move it from Applications to the Bin, then run this installer again."
fi
if ! mv "$NEW" "$DEST"; then
  [ -d "$OLD" ] && mv "$OLD" "$DEST"
  fail "The new NOVA could not be moved into place. The old one has been kept." "Run this installer again."
fi
rm -rf "$OLD" 2>/dev/null
VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$DEST/Contents/Info.plist")"
echo "NOVA $VERSION is installed."
note "installed $VERSION"

[ -n "$NOVA_INSTALL_NO_OPEN" ] && exit 0
echo "Opening it..."
ARGS=()
if [ -n "$NOVA_HOME" ]; then
  ARGS=(-n --env "NOVA_HOME=$NOVA_HOME" --env "NOVA_PORT=$PORT" --env NOVA_OPEN=0 --env NOVA_NO_ALERTS=1)
fi
if open ${ARGS[@]+"${ARGS[@]}"} "$DEST"; then
  for _ in $(seq 1 90); do
    if curl -sf --noproxy '*' --max-time 2 "http://127.0.0.1:$PORT/api/version" >/dev/null 2>&1; then
      echo "NOVA is running. You can close this window."
      note "started $VERSION"
      exit 0
    fi
    sleep 1
  done
fi
echo
echo "NOVA $VERSION is installed, but it has not started yet."
echo "- If a window asks for Apple's developer tools, press Install, then open NOVA from Applications."
echo "- If macOS says it cannot verify NOVA, open System Settings > Privacy & Security and press Open Anyway."
echo "- Otherwise open NOVA from Applications. Details: Library/Application Support/NOVA/logs/app.log"
note "installed $VERSION but it did not answer within 90 seconds"
exit 2
