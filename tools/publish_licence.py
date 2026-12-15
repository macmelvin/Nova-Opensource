#!/usr/bin/env python3
"""Make a customer's monthly licence file, ready to publish. Uses the openssl that comes with macOS.

  python3 tools/publish_licence.py new-id
      Prints a random customer ID. Give it to the customer once; they paste it on the licence screen.
  python3 tools/publish_licence.py PRIVATE_KEY CUSTOMER_ID "Customer reference" YYYY-MM-DD OUTPUT_FOLDER
      Writes OUTPUT_FOLDER/licences/CUSTOMER_ID.txt with a code that works up to and including that day.

Publishing is a separate, deliberate step, and it makes the file public. Only do it when you mean to.
Copy the licences folder to the GitHub Pages branch (see docs/RELEASING.md). Never publish the private key.
"""
import datetime
import secrets
import string
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nova import licence  # noqa: E402

ALPHABET = string.ascii_letters + string.digits


def sign_with(private):
    def sign(message):
        return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private)],
                              input=message, check=True, stdout=subprocess.PIPE).stdout
    return sign


def main(args):
    if args == ["new-id"]:
        print("".join(secrets.choice(ALPHABET) for _ in range(24)))
        return
    if len(args) != 5:
        raise SystemExit(__doc__)
    private, customer, holder, until, output = args
    if not licence.CUSTOMER.fullmatch(customer):
        raise SystemExit("The customer ID must be 16 to 40 letters or digits. Use new-id to make one.")
    try:
        datetime.date.fromisoformat(until)
    except ValueError:
        raise SystemExit("The last day must look like 2027-01-31.")
    folder = Path(output) / "licences"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (customer + ".txt")
    target.write_text(licence.make(sign_with(private), holder.strip(), until) + "\n", encoding="utf-8")
    print("Wrote %s" % target)


if __name__ == "__main__":
    main(sys.argv[1:])
