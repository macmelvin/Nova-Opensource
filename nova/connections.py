"""Which real accounts are connected, and what NOVA may do with them.

The owner changes this in Setup & updates (which asks for the passcode again each time) or
in a terminal:  python3 -m nova.connect. Nothing else can connect an account or widen a permission.

Passwords live in the macOS Keychain, or Windows Credential Manager. connections.json holds
no secrets. On any other system they are not stored at all.
Everything starts read-only.
"""
import json
import subprocess
from pathlib import Path

from . import platforms, wincred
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
        saved = json.loads(path.read_text(encoding="utf-8"))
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


def _secure_store():
    if platforms.is_mac():
        return "Keychain"
    if platforms.is_windows():
        return "Windows Credential Manager"
    raise ConnectionsError("This system has no secure place NOVA can use for passwords, "
                           "so none are saved.")


def store_secret(service, account, value):
    if _secure_store() == "Keychain":
        _security("add-generic-password -U -s %s -a %s -w %s"
                  % (service, _quoted(account), _quoted(value)))
    else:
        try:
            wincred.store(service, account, value)
        except OSError as err:
            raise ConnectionsError("Windows Credential Manager did not save it: %s." % err)
    if read_secret(service, account) != value:
        raise ConnectionsError("The %s did not save it." % _secure_store())


def read_secret(service, account):
    name = _secure_store()
    if name == "Keychain":
        run = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service,
                              "-a", account, "-w"], capture_output=True, text=True, timeout=60)
        found = run.stdout.rstrip("\n") if run.returncode == 0 else None
    else:
        try:
            found = wincred.read(service, account)
        except (OSError, UnicodeError):
            found = None
    if found is None:
        raise ConnectionsError("Nothing saved for %s in the %s." % (account, name))
    return found


def delete_secret(service, account):
    if _secure_store() == "Keychain":
        subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", service, "-a", account],
                       capture_output=True, timeout=60)
    else:
        wincred.delete(service, account)


def store_password(address, password):
    store_secret(SERVICE, address, password)


def read_password(address):
    return read_secret(SERVICE, address)


def delete_password(address):
    delete_secret(SERVICE, address)
