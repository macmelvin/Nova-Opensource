"""Which real accounts are connected, and what NOVA may do with them.

Only the owner changes this, in a terminal:  python3 -m nova.connect
The web page cannot connect an account or widen a permission.

Passwords live in the macOS Keychain. connections.json holds no secrets.
Everything starts read-only.
"""
import json
import subprocess
from pathlib import Path

from .auth import write_private

SERVICE = "nova-mail"
EMPTY = {"mail": [], "calendar": None}


class ConnectionsError(Exception):
    pass


def load(data_dir):
    path = Path(data_dir) / "connections.json"
    if not path.exists():
        return dict(EMPTY, mail=[])
    try:
        saved = json.loads(path.read_text())
        return {"mail": list(saved.get("mail") or []), "calendar": saved.get("calendar")}
    except (OSError, ValueError, AttributeError, TypeError):
        # Never fall back to something more permissive than what was saved.
        raise ConnectionsError("The connections file is damaged: %s" % path)


def save(data_dir, config):
    write_private(Path(data_dir) / "connections.json", json.dumps(config, indent=2).encode())


def _security(command):
    """Run one Keychain command through stdin, so a password never appears in the process list."""
    return subprocess.run(["/usr/bin/security", "-i"], input=command + "\n",
                          capture_output=True, text=True, timeout=60)


def _quoted(value):
    if not value or any(c in value for c in '"\\\r\n'):
        raise ConnectionsError("Quotes, backslashes and line breaks can't be stored.")
    return '"%s"' % value


def store_secret(service, account, value):
    _security("add-generic-password -U -s %s -a %s -w %s"
              % (service, _quoted(account), _quoted(value)))
    if read_secret(service, account) != value:
        raise ConnectionsError("The Keychain did not save it.")


def read_secret(service, account):
    run = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service,
                          "-a", account, "-w"], capture_output=True, text=True, timeout=60)
    if run.returncode != 0:
        raise ConnectionsError("Nothing saved for %s in the Keychain." % account)
    return run.stdout.rstrip("\n")


def delete_secret(service, account):
    subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", service, "-a", account],
                   capture_output=True, timeout=60)


def store_password(address, password):
    store_secret(SERVICE, address, password)


def read_password(address):
    return read_secret(SERVICE, address)


def delete_password(address):
    delete_secret(SERVICE, address)
