#!/bin/sh
# Copy NOVA's data into an encrypted disk image (AES-256). See docs/DATA-PROTECTION.md.
# It only COPIES. Your original folder is never changed or deleted.
#
#   tools/protect_data.sh            show what would happen
#   tools/protect_data.sh --copy     make the image and copy (asks you for a password)
set -eu
cd "$(dirname "$0")/.."
SOURCE="${NOVA_DATA_DIR:-$PWD/data}"
IMAGE="${NOVA_IMAGE:-$HOME/NovaData.sparsebundle}"
VOLUME="${NOVA_VOLUME:-NovaData}"
MOUNT="/Volumes/$VOLUME"   # where macOS opens an image with this name
PORT="${NOVA_PORT:-8830}"

[ -d "$SOURCE" ] || { echo "No data folder at $SOURCE"; exit 1; }
echo "Data to protect:  $SOURCE ($(du -sh "$SOURCE" | cut -f1))"
echo "Encrypted image:  $IMAGE"
echo "Opens at:         $MOUNT"
if [ "${1:-}" != "--copy" ]; then
  echo "Nothing done. Run again with --copy to go ahead."
  exit 0
fi
[ ! -e "$IMAGE" ] || { echo "The image already exists. Nothing done."; exit 1; }
[ ! -e "$MOUNT" ] || { echo "Something is already open at $MOUNT. Eject it first."; exit 1; }
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "NOVA is running. Stop it (Ctrl+C) first, so nothing changes during the copy."
  exit 1
fi

# NOVA_IMAGE_PASS_FILE is for testing; normally macOS asks you to type the password.
hdi() {
  if [ -n "${NOVA_IMAGE_PASS_FILE:-}" ]; then hdiutil "$@" -stdinpass <"$NOVA_IMAGE_PASS_FILE"
  else hdiutil "$@"; fi
}
hdi create -size 4g -type SPARSEBUNDLE -fs APFS -encryption AES-256 -volname "$VOLUME" "$IMAGE" >/dev/null
hdi attach "$IMAGE" -nobrowse >/dev/null
[ -d "$MOUNT" ] || { echo "The image did not open at $MOUNT. Delete $IMAGE and ask for help."; exit 1; }
mkdir -m 700 "$MOUNT/data"
cp -Rp "$SOURCE"/. "$MOUNT/data/"
if diff -r "$SOURCE" "$MOUNT/data" >/dev/null; then
  echo "Copied and checked: every file matches."
else
  echo "The copy does not match. Keep using the original and delete $IMAGE."
  exit 1
fi
cat <<EOF

To use the protected copy:   NOVA_DATA_DIR=$MOUNT/data ./run.sh
To lock it afterwards:       hdiutil detach $MOUNT
To open it next time:        hdiutil attach $IMAGE
To go back:                  ./run.sh   (uses your original folder, which is untouched)
EOF
