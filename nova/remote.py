"""Remote access from your own other devices. OFF unless you turn it on in a terminal.

The normal NOVA address stays on this computer only. Turning remote access on adds a
second, encrypted (HTTPS) door on one private network address. To get through it a device
needs both: a one-time pairing code from this computer, and your passcode. Through that
door only everyday features work; setup and anything that reaches outside this computer
stays here.

  python3 -m nova.remote                      status and safety checks
  python3 -m nova.remote enable --address 192.168.1.20
  python3 -m nova.remote pair                 one-time code for a new device
  python3 -m nova.remote devices
  python3 -m nova.remote revoke ID|all
  python3 -m nova.remote disable
"""
import getpass
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import config, platforms, sysmon
from .auth import Auth, AuthError, write_private
from .device import Device, DeviceError

PORT = 8843
PAIR_SECONDS = 600
PAIR_TRIES = 5
DEVICE_SECONDS = 90 * 86400
IDLE_SECONDS = 3600  # a remote sign-in ends after an hour without use
CERT_DAYS = 825
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I
# 100.64.0.0/10 is what private mesh networks such as Tailscale hand out.
SHARED = ipaddress.ip_network("100.64.0.0/10")


class RemoteError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _hash(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def private_address(text):
    """The address as text, if it is reachable only from a private network."""
    try:
        address = ipaddress.ip_address(str(text))
    except ValueError:
        raise RemoteError("Give a number address such as 192.168.1.20.")
    if address.version != 4 or address.is_unspecified or address.is_multicast \
            or not (address.is_private or address in SHARED):
        raise RemoteError("Only a private network address is allowed, never a public one or 0.0.0.0.")
    return str(address)


def openssl():
    found = "/usr/bin/openssl" if os.path.exists("/usr/bin/openssl") else shutil.which("openssl")
    if not found:
        raise RemoteError("OpenSSL was not found.")
    return found


class Remote:
    def __init__(self, data_dir, auth, device, filevault=sysmon.filevault_status, clock=time.time):
        self.data = Path(data_dir)
        self.directory = self.data / "remote"
        self.path = self.directory / "config.json"
        self.cert, self.key = self.directory / "cert.pem", self.directory / "key.pem"
        self.auth, self.device, self.filevault, self.clock = auth, device, filevault, clock
        self.lock = threading.RLock()
        self.sessions = {}  # session token -> [paired device id, last used]
        self.listening = ""  # the address being served, once the HTTPS door is open

    # --- settings -------------------------------------------------------------
    def settings(self):
        empty = {"enabled": False, "address": "", "port": PORT, "devices": {}, "pairing": None,
                 "installation": ""}
        try:
            saved = dict(empty, **json.loads(self.path.read_text(encoding="utf-8")))
            # Settings copied from another computer count for nothing here.
            return saved if saved["installation"] == self.device.info()["id"] else empty
        except (OSError, ValueError, TypeError, DeviceError):
            return empty  # missing or damaged means off

    def _save(self, settings):
        settings["installation"] = self.device.info()["id"]
        write_private(self.path, json.dumps(settings, indent=2).encode())

    # --- safety checks ----------------------------------------------------------
    def checks(self, address):
        """[(passed, what must be true, how to fix it)] — all must pass before enabling."""
        try:
            info = self.device.info()
        except DeviceError:
            info = {"mode": ""}
        try:
            address = private_address(address)
            private = True
        except RemoteError:
            private = False
        loose = [p.name for p in [self.data] + list(self.data.glob("*"))
                 if p.exists() and os.name != "nt" and p.stat().st_mode & 0o077]
        unsupported = [] if platforms.is_mac() else [
            (False, "Remote access is only available on a Mac for now",
             "NOVA can't yet check disk encryption or file privacy on this system")]
        return unsupported + [
            (self.auth.configured(), "A passcode is set", "python3 -m nova.auth"),
            (info["mode"] == "host", "This computer is set up as the host",
             "python3 -m nova.device mode host"),
            (self.filevault() == "On", "Disk encryption (FileVault) is on",
             "System Settings > Privacy & Security > FileVault"),
            (not loose, "Your data is readable only by you",
             "Start NOVA once with ./run.sh, which tightens it"),
            (private, "The address is on a private network",
             "Use this computer's home-network or private-VPN address"),
        ]

    # --- turning on and off -------------------------------------------------------
    def make_certificate(self, address):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The name constraints mean that, even if a device is told to trust this certificate,
        # it can't be used to impersonate any other website.
        text = ("[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
                "[dn]\nCN=NOVA private host\n"
                "[ext]\nbasicConstraints=critical,CA:TRUE,pathlen:0\n"
                "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign\n"
                "extendedKeyUsage=serverAuth\n"
                "subjectAltName=IP:%s\n"
                "nameConstraints=critical,permitted;IP:%s/255.255.255.255,permitted;DNS:nova.invalid\n"
                % (address, address))
        with tempfile.TemporaryDirectory(dir=str(self.directory)) as tmp:
            conf, key, cert = (Path(tmp) / n for n in ("conf", "key.pem", "cert.pem"))
            conf.write_text(text, encoding="utf-8")
            done = subprocess.run(
                [openssl(), "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
                 "-days", str(CERT_DAYS), "-config", str(conf), "-keyout", str(key), "-out", str(cert)],
                capture_output=True, timeout=60)
            if done.returncode != 0:
                raise RemoteError("The certificate could not be made.")
            write_private(self.key, key.read_bytes())
            write_private(self.cert, cert.read_bytes())

    def fingerprint(self):
        try:
            der = ssl.PEM_cert_to_DER_cert(self.cert.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return ":".join("%02X" % b for b in hashlib.sha256(der).digest())

    def enable(self, passcode, address, port=PORT):
        """The owner's approval: needs the passcode and every safety check."""
        failed = [what for ok, what, _ in self.checks(address) if not ok]
        if failed:
            raise RemoteError("Not ready: %s." % "; ".join(failed))
        if not 1024 <= port <= 65535:
            raise RemoteError("Use a port between 1024 and 65535.")
        self.auth.logout(self.auth.login(passcode))  # proves it is you
        address = private_address(address)
        with self.lock:
            settings = self.settings()
            if settings["address"] != address or not self.cert.exists():
                self.make_certificate(address)
                settings["devices"] = {}  # a new certificate means pairing again
            settings.update(enabled=True, address=address, port=port, pairing=None)
            self._save(settings)

    def disable(self):
        with self.lock:
            settings = self.settings()
            settings.update(enabled=False, pairing=None)
            if self.path.exists():
                self._save(settings)
            self.sessions.clear()

    def active(self):
        """May the HTTPS door answer right now?"""
        try:
            return (self.settings()["enabled"] and self.auth.configured()
                    and self.device.info()["mode"] == "host")
        except DeviceError:
            return False

    # --- pairing and devices --------------------------------------------------------
    def new_pairing_code(self):
        with self.lock:
            settings = self.settings()
            if not settings["enabled"]:
                raise RemoteError("Remote access is off.")
            code = "".join(secrets.choice(ALPHABET) for _ in range(10))
            settings["pairing"] = {"hash": _hash(code), "expires": self.clock() + PAIR_SECONDS,
                                   "tries": PAIR_TRIES}
            self._save(settings)
            return code[:5] + "-" + code[5:]

    def pair(self, code, name):
        """Swap a one-time code for a long-lived device secret."""
        with self.lock:
            settings = self.settings()
            waiting = settings.get("pairing")
            if not waiting or waiting["expires"] < self.clock():
                raise RemoteError("No pairing code is waiting. Make a new one on the NOVA computer.", 403)
            typed = re.sub(r"[^A-Z0-9]", "", str(code).upper())
            if not secrets.compare_digest(_hash(typed), waiting["hash"]):
                waiting["tries"] -= 1
                if waiting["tries"] <= 0:
                    settings["pairing"] = None
                self._save(settings)
                raise RemoteError("That code is wrong.", 403)
            secret = secrets.token_urlsafe(32)
            identifier = secrets.token_hex(4)
            name = " ".join(str(name).split())[:40] or "Unnamed device"
            settings["devices"][identifier] = {"name": name, "hash": _hash(secret),
                                               "added": self.clock()}
            settings["pairing"] = None
            self._save(settings)
            return "%s.%s" % (identifier, secret)

    def device_for(self, cookie):
        identifier, _, secret = str(cookie).partition(".")
        found = self.settings()["devices"].get(identifier)
        if found and secrets.compare_digest(_hash(secret), found["hash"]) \
                and self.clock() - found["added"] < DEVICE_SECONDS:
            return identifier
        return None

    def devices(self):
        return [{"id": i, "name": d["name"], "added": time.strftime("%Y-%m-%d", time.localtime(d["added"])),
                 "signed_in": any(s[0] == i and self.clock() - s[1] <= IDLE_SECONDS
                                  for s in self.sessions.values())}
                for i, d in self.settings()["devices"].items()]

    def revoke(self, identifier):
        """Forget a device (or "all"). It is shut out at once."""
        with self.lock:
            settings = self.settings()
            gone = list(settings["devices"]) if identifier == "all" else [identifier]
            if identifier != "all" and identifier not in settings["devices"]:
                raise RemoteError("There is no device with that ID.", 404)
            for i in gone:
                settings["devices"].pop(i, None)
            if identifier == "all":
                settings["pairing"] = None
            self._save(settings)
            for token, (device, _) in list(self.sessions.items()):
                if device in gone:
                    del self.sessions[token]
                    self.auth.logout(token)

    # --- sign-in sessions ----------------------------------------------------------
    def bind(self, token, device):
        """A sign-in made through this door works only from the device that made it."""
        with self.lock:
            self.sessions[token] = [device, self.clock()]

    def session_ok(self, token, device, active):
        with self.lock:
            found = self.sessions.get(token)
            if not found or found[0] != device:
                return False
            if self.clock() - found[1] > IDLE_SECONDS:
                del self.sessions[token]
                self.auth.logout(token)
                return False
            if active:
                found[1] = self.clock()
            return True

    def status(self):
        settings = self.settings()
        return {"enabled": settings["enabled"], "listening": self.listening,
                "address": ("https://%s:%d/" % (settings["address"], settings["port"])
                            if settings["enabled"] else ""),
                "devices": self.devices()}


def main(argv=None):
    os.umask(0o077)
    args = sys.argv[1:] if argv is None else argv
    auth, device = Auth(config.DATA_DIR), Device(config.DATA_DIR)
    remote = Remote(config.DATA_DIR, auth, device)
    try:
        if args[:2] == ["enable", "--address"] and len(args) in (3, 5):
            port = int(args[4]) if len(args) == 5 and args[3] == "--port" else PORT
            address = private_address(args[2])
            results = remote.checks(address)
            for ok, what, fix in results:
                print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "  →  " + fix))
            if not all(ok for ok, _, _ in results):
                raise SystemExit("Remote access stays off.")
            print("\nDevices on the network that can reach %s will be able to see NOVA's\n"
                  "pairing page at https://%s:%d/. Nothing is opened to the internet." % (address, address, port))
            if input("Type ENABLE to approve: ").strip() != "ENABLE":
                raise SystemExit("Nothing changed.")
            remote.enable(getpass.getpass("Your NOVA passcode: "), address, port)
            print("\nOn. Restart NOVA, then run: python3 -m nova.remote pair")
            print("Certificate fingerprint (check it matches on your device):\n%s" % remote.fingerprint())
            print("Certificate file: %s" % remote.cert)
        elif args == ["disable"]:
            remote.disable()
            print("Remote access is off. Paired devices are shut out now.")
        elif args == ["pair"]:
            print("On your other device, open %s\nand enter this code within 10 minutes:\n\n  %s\n"
                  % (remote.status()["address"] or "(remote access is off)", remote.new_pairing_code()))
        elif args == ["devices"]:
            for d in remote.devices():
                print("%s  %s  (paired %s)" % (d["id"], d["name"], d["added"]))
            print("" if remote.devices() else "No paired devices.")
        elif args[:1] == ["revoke"] and len(args) == 2:
            remote.revoke(args[1])
            print("Removed.")
        elif not args:
            status = remote.status()
            print("Remote access: %s" % ("ON at " + status["address"] if status["enabled"] else "OFF"))
            for ok, what, fix in remote.checks(remote.settings()["address"] or "")[:4]:
                print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "  →  " + fix))
        else:
            raise SystemExit(__doc__)
    except (RemoteError, AuthError, DeviceError, ValueError) as err:
        raise SystemExit("%s Nothing changed." % err)


if __name__ == "__main__":
    main()
