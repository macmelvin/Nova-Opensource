#!/usr/bin/env python3
"""Make signed NOVA updates. Uses the openssl that comes with macOS.

  python3 tools/make_update.py new-key FOLDER
      Once. Writes the private key (keep it secret, off GitHub) and the public key
      (build it into the app with tools/build_mac.py --update-key).
  python3 tools/make_update.py build PRIVATE_KEY VERSION OUTPUT_FOLDER
      Packs this source folder's program as an update.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nova import platforms, updates  # noqa: E402


def new_key(folder, passphrase=True):
    folder = Path(folder).resolve()
    if platforms.inside(str(folder), str(ROOT)):
        raise SystemExit("Keep the key outside the NOVA source folder, so it never reaches GitHub.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private, public = folder / "nova-update-private.pem", folder / "nova-update-public.json"
    if private.exists():
        raise SystemExit("There is already a key there. It was not overwritten.")
    os.umask(0o077)
    command = ["openssl", "genrsa"] + (["-aes256"] if passphrase else []) + ["-out", str(private), "3072"]
    subprocess.run(command, check=True, capture_output=not passphrase)
    modulus = subprocess.run(["openssl", "rsa", "-in", str(private), "-noout", "-modulus"],
                             check=True, stdout=subprocess.PIPE).stdout.decode()
    public.write_text(json.dumps({"n": modulus.strip().split("=", 1)[1], "e": 65537}), encoding="utf-8")
    return private, public


def signer(private):
    def sign(message):
        return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private)],
                              input=message, check=True, stdout=subprocess.PIPE).stdout
    return sign


def main(args):
    if len(args) == 2 and args[0] == "new-key":
        private, public = new_key(args[1])
        print("Private key (secret, back it up): %s" % private)
        print("Public key (build into the app):  %s" % public)
    elif len(args) == 4 and args[0] == "build":
        target = Path(args[3]) / ("NOVA-%s%s" % (args[2], updates.SUFFIX))
        updates.build(ROOT, target, args[2], signer(args[1]))
        print("Wrote %s" % target)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
