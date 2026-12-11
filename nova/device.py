"""This installation: who it is, how it is used, and whether it runs scheduled work.

data/device.json belongs to one computer. If the data folder turns up on another one (a
copy or a restored backup), it gets a new identity and runs nothing on a schedule until
you say so, so that two computers never carry out the same automation.

  python3 -m nova.device                     show this installation
  python3 -m nova.device name "Study Mac"
  python3 -m nova.device mode standalone|host|client
  python3 -m nova.device release --to ID     stop scheduled work here, print a handover code
  python3 -m nova.device claim CODE          take over, on the computer the code names
  python3 -m nova.device claim --old-device-gone
  python3 -m nova.device autostart           how to start NOVA again after a restart
"""
import hashlib
import json
import os
import platform
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path

from . import config, platforms
from .auth import write_private
from .studio import device_mark
from .when import now_sg

MODES = {
    "standalone": "Standalone: NOVA and the AI model on this computer, for this computer only",
    "host": "Host: this computer stays on and may serve your other devices",
    "client": "Client: you use NOVA from here, but another computer runs scheduled work",
}


class DeviceError(Exception):
    pass


def _lock_file(handle):
    """Take an exclusive lock that the system drops if NOVA stops. Raises OSError if taken."""
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _check(epoch, target):
    return hashlib.sha256(("nova handover %d %s" % (epoch, target)).encode()).hexdigest()[:8]


class Device:
    def __init__(self, data_dir, mark=device_mark):
        self.directory = Path(data_dir)
        self.path = self.directory / "device.json"
        self.mark = mark
        self.lock = threading.RLock()
        self._held = None  # the open scheduler lock

    def info(self):
        with self.lock:
            if self.path.exists():
                try:
                    saved = json.loads(self.path.read_text(encoding="utf-8"))
                    assert saved["mode"] in MODES and isinstance(saved["id"], str)
                    assert isinstance(saved["owner"], bool) and isinstance(saved["epoch"], int)
                except (OSError, ValueError, KeyError, TypeError, AssertionError):
                    # Never guess that this computer may run things.
                    raise DeviceError("This file is damaged: %s" % self.path)
                if saved.get("mark") == self.mark():
                    return saved
                fresh = self._new(owner=False)
                fresh.update(epoch=saved["epoch"], copied_from=saved["id"][:8])
            else:
                fresh = self._new(owner=True)
            self._save(fresh)
            return fresh

    def _new(self, owner):
        return {"id": uuid.uuid4().hex, "name": "%s computer" % (
                    "Mac" if platforms.is_mac() else platform.system() or "This"),
                "mark": self.mark(), "mode": "standalone", "owner": owner, "epoch": 1,
                "created": now_sg().isoformat(), "owner_since": None}

    def _save(self, data):
        write_private(self.path, json.dumps(data, indent=2).encode())

    def _change(self, **changes):
        with self.lock:
            data = dict(self.info(), **changes)
            self._save(data)
            return data

    def set_name(self, name):
        name = " ".join(str(name).split())
        if not 0 < len(name) <= 40:
            raise DeviceError("Use a name of up to 40 characters.")
        return self._change(name=name)

    def set_mode(self, mode):
        if mode not in MODES:
            raise DeviceError("Choose standalone, host or client.")
        return self._change(mode=mode)

    # --- who runs scheduled work -------------------------------------------------
    def release(self, target):
        """Stop scheduled work here first, then give a code for the other computer."""
        with self.lock:
            data = self.info()
            target = str(target).strip().lower()
            if not data["owner"]:
                raise DeviceError("This computer is not running scheduled work.")
            if len(target) < 8 or any(c not in "0123456789abcdef" for c in target) \
                    or data["id"].startswith(target):
                raise DeviceError("Give the other computer's ID, from: python3 -m nova.device")
            epoch = data["epoch"] + 1
            self._change(owner=False, epoch=epoch, released_to=target[:8])
            self._unlock()
            return "NOVA-%d-%s-%s" % (epoch, target[:8], _check(epoch, target[:8]))

    def claim(self, code=None, old_device_gone=False):
        with self.lock:
            data = self.info()
            if data["owner"]:
                raise DeviceError("This computer already runs scheduled work.")
            if data["mode"] == "client":
                raise DeviceError("A client does not run scheduled work. Change the mode first.")
            if old_device_gone:
                epoch = data["epoch"] + 1
            else:
                parts = str(code).strip().split("-")
                if len(parts) != 4 or parts[0] != "NOVA" or not parts[1].isdigit() \
                        or parts[3] != _check(int(parts[1]), parts[2]):
                    raise DeviceError("That handover code is not complete. Copy it again.")
                epoch = int(parts[1])
                if not data["id"].startswith(parts[2]):
                    raise DeviceError("That code is for a different computer.")
                if epoch <= data["epoch"] and data.get("last_claim") == code:
                    raise DeviceError("That code has been used.")
            # Anything due before this moment was the other computer's job.
            return self._change(owner=True, epoch=max(epoch, data["epoch"] + 1),
                                owner_since=now_sg().replace(microsecond=0).isoformat(),
                                last_claim=code, released_to="")

    def owner_since(self):
        since = self.info().get("owner_since")
        return datetime.fromisoformat(since) if since else None

    def scheduling(self):
        """(True, "") if this process should run scheduled work, else (False, why)."""
        with self.lock:
            try:
                data = self.info()
            except DeviceError as err:
                return False, str(err)
            if data["mode"] == "client" or not data["owner"]:
                self._unlock()
                return False, ("This is set up as a client." if data["mode"] == "client"
                               else "Another computer is in charge of scheduled work.")
            if self._held is None:
                handle = os.open(str(self.directory / "scheduler.lock"), os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    _lock_file(handle)
                except OSError:
                    os.close(handle)
                    return False, "Another NOVA window on this computer is running scheduled work."
                self._held = handle
            return True, ""

    def may_schedule(self):
        return self.scheduling()[0]

    def _unlock(self):
        if self._held is not None:
            os.close(self._held)
            self._held = None

    def close(self):
        with self.lock:
            self._unlock()


def autostart_text(root, data_dir):
    """Instructions only. NOVA never installs this itself."""
    if platforms.is_windows():
        return """To start NOVA whenever you sign in to Windows, run this in a Command Prompt:
  schtasks /create /tn NOVA /sc onlogon /rl limited /tr "\\"%s\\""

To stop it starting:  schtasks /delete /tn NOVA

No passcode or key is stored. NOVA starts locked; scheduled automations and backups wait
until you enter your passcode once. (Not yet tested on a real Windows computer.)""" % (
            str(root).rstrip("/\\") + "\\run.cmd")
    if not platforms.is_mac():
        return "Starting NOVA at login is not set up for this system."
    return """To start NOVA again whenever you log in on this Mac, save the text below as
~/Library/LaunchAgents/local.nova.plist and then run:
  launchctl load ~/Library/LaunchAgents/local.nova.plist

<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.nova</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>%s</string></array>
  <key>EnvironmentVariables</key><dict><key>NOVA_DATA_DIR</key><string>%s</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
</dict></plist>

No passcode or key is stored. After a restart:
  - NOVA starts locked. Reminders and the daily briefing work straight away.
  - Scheduled automations wait until you enter your passcode once.
  - With FileVault on, someone must first log in to the Mac itself.""" % (
        _xml(Path(root) / "run.sh"), _xml(data_dir))


def _xml(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main(argv=None):
    os.umask(0o077)
    args = sys.argv[1:] if argv is None else argv
    device = Device(config.DATA_DIR)
    try:
        if args[:1] == ["name"] and len(args) == 2:
            device.set_name(args[1])
        elif args[:1] == ["mode"] and len(args) == 2:
            device.set_mode(args[1])
        elif args[:2] == ["release", "--to"] and len(args) == 3:
            print("Scheduled work is now OFF here. On the other computer, run:")
            print("  python3 -m nova.device claim %s" % device.release(args[2]))
        elif args == ["claim", "--old-device-gone"]:
            print("Only continue if NOVA on the old computer will never run again, or you have")
            print("released it there. Otherwise both would carry out the same automations.")
            if input("Type TAKE OVER to continue: ").strip() != "TAKE OVER":
                raise SystemExit("Nothing changed.")
            device.claim(old_device_gone=True)
        elif args[:1] == ["claim"] and len(args) == 2:
            device.claim(args[1])
        elif args == ["autostart"]:
            print(autostart_text(config.ROOT, config.DATA_DIR))
            return
        elif args:
            raise SystemExit(__doc__)
        data = device.info()
    except DeviceError as err:
        raise SystemExit("%s Nothing changed." % err)
    print("Name: %s\nID: %s\nMode: %s\nScheduled work: %s" % (
        data["name"], data["id"][:8], MODES[data["mode"]],
        "runs here" if data["owner"] and data["mode"] != "client" else "does not run here"))
    if data["owner"] and data["mode"] != "client" and data.get("owner_since"):
        print("Switch each automation on in NOVA's Automations screen if it is off.")


if __name__ == "__main__":
    main()
