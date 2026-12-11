#!/bin/sh
# Optional: use Tavily for full web search instead of Wikipedia only.
# Create a free key yourself at https://app.tavily.com (1,000 searches a month, no card).
set -eu
cd "$(dirname "$0")/.."
printf 'Paste your Tavily key (it will not be shown), or press Enter to remove it: '
stty -echo; read -r KEY; stty echo; echo
mkdir -p data
if [ -z "$KEY" ]; then rm -f data/tavily.key; echo "Removed. NOVA will search Wikipedia."; exit 0; fi
(umask 077; printf '%s\n' "$KEY" > data/tavily.key)
echo "Saved to data/tavily.key (private, not sent to GitHub). NOVA will use it at once."
