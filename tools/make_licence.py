#!/usr/bin/env python3
"""Issue a monthly NOVA licence code. Uses the openssl that comes with macOS.

  python3 tools/make_licence.py PRIVATE_KEY "Who it is for" YYYY-MM-DD
      Prints a code that works up to and including that day. Give it to the customer.
  python3 tools/make_licence.py PRIVATE_KEY "Your name" lifetime
      Prints a code that never ends, for your own copy.

PRIVATE_KEY is the same key that signs NOVA updates (tools/make_update.py new-key). Keep it outside this folder.
"""
import datetime
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nova import licence  # noqa: E402


def sign_with(private):
    def sign(message):
        return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private)],
                              input=message, check=True, stdout=subprocess.PIPE).stdout
    return sign


def main(args):
    if len(args) != 3:
        raise SystemExit(__doc__)
    private, holder, until = args
    if until == "lifetime":
        until = "9999-12-31"
    try:
        datetime.date.fromisoformat(until)
    except ValueError:
        raise SystemExit("The last day must look like 2027-01-31, or say lifetime.")
    if not holder.strip():
        raise SystemExit("Give a name or reference for who the code is for.")
    print(licence.make(sign_with(private), holder.strip(), until))


if __name__ == "__main__":
    main(sys.argv[1:])
