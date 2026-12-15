#!/usr/bin/env bash
# Sign a customer's licence and publish it to the licence repository in one step.
#
#   LICENCE_REPO=~/path/to/licence-repo-clone \
#   tools/issue_licence.sh PRIVATE_KEY CUSTOMER_ID "Customer reference" YYYY-MM-DD
#
# PRIVATE_KEY is your licence signing key (you will be asked for its passphrase once).
# LICENCE_REPO is a local clone of the public licence repository (see docs/RELEASING.md).
# The script signs the file in a temporary folder, copies it into the clone, commits and pushes.
# Pushing makes the file public, so run it only when you mean to.
set -euo pipefail

if [ "$#" -ne 4 ]; then
  sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
fi
if [ -z "${LICENCE_REPO:-}" ]; then
  echo "Set LICENCE_REPO to your local clone of the licence repository." >&2
  exit 2
fi

KEY="$1"
CUSTOMER="$2"
HOLDER="$3"
UNTIL="$4"
REPO="${LICENCE_REPO/#\~/$HOME}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -d "$REPO/.git" ]; then
  echo "LICENCE_REPO is not a git clone: $REPO" >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Sign in a temporary folder. The passphrase prompt comes from openssl, not from this script.
python3 "$ROOT/tools/publish_licence.py" "$KEY" "$CUSTOMER" "$HOLDER" "$UNTIL" "$WORK"

FILE="licences/$CUSTOMER.txt"
mkdir -p "$REPO/licences"
cp "$WORK/licences/$CUSTOMER.txt" "$REPO/$FILE"

cd "$REPO"
git pull --ff-only --quiet origin main
git add "$FILE"
if git diff --cached --quiet; then
  echo "Nothing changed for $CUSTOMER; not pushing."
  exit 0
fi
git commit --quiet -m "Licence for $CUSTOMER until $UNTIL" -m "Co-Authored-By: Claude Haiku 5.5 <noreply@anthropic.com>"
git push --quiet origin HEAD:main
echo "Published $FILE. The app will pick it up within a day."
