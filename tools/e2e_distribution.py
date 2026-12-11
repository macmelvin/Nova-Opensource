"""What a customer actually gets: build the customer installer with a throwaway test key,
install from the disk image into a temporary folder, then update, roll back and check that
two installations can't open each other's data. Nothing is published.

  python3 tools/e2e_distribution.py
"""
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import build_mac  # noqa: E402
import make_update  # noqa: E402
from nova import __version__, updates  # noqa: E402

PASS = "correct horse battery"
results = []


def check(label, ok):
    results.append(bool(ok))
    print("%s  %s" % ("PASS" if ok else "FAIL", label), flush=True)


class Customer:
    def __init__(self, app, home, port):
        self.app, self.home, self.port = app, home, port
        self.cookie, self.build, self.process = "", "", None
        # No developer tools, no GitHub sign-in: only what the app itself sets, plus where
        # to put things for this test.
        self.env = {"HOME": str(home / "user"), "PATH": "/usr/bin:/bin", "NOVA_HOME": str(home),
                    "NOVA_PORT": str(port), "NOVA_OPEN": "0", "NOVA_NO_ALERTS": "1",
                    "NOVA_LAUNCH_AGENTS": str(home / "agents")}

    def call(self, path, body=None):
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path),
            None if body is None else json.dumps(body).encode(),
            {"Content-Type": "application/json", "Cookie": self.cookie, "X-Nova-Build": self.build})
        try:
            reply = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60)
        except urllib.error.HTTPError as err:
            reply = err
        if reply.headers.get("Set-Cookie"):
            self.cookie = reply.headers["Set-Cookie"].split(";")[0]
        return reply.status, json.loads(reply.read() or b"{}")

    def wait(self):
        for _ in range(200):
            try:
                self.build = self.call("/api/version")[1]["build"]
                return True
            except Exception:
                time.sleep(0.2)
        return False

    def start(self):
        self.cookie = ""
        self.process = subprocess.Popen([str(self.app / "Contents" / "MacOS" / "NOVA")], env=self.env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        start_new_session=True)
        return self.wait()

    def restart(self):
        self.call("/api/setup/restart", {})
        time.sleep(3)
        self.cookie = ""
        return self.wait() and self.call("/api/auth/login", {"passcode": PASS})[0] == 200

    def stop(self):
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
            time.sleep(1)

    def titles(self):
        return [t["title"] for t in self.call("/api/tasks")[1].get("tasks", [])]

    def version(self):
        return self.call("/api/setup/status", {})[1].get("version")

    def disk(self):
        return b"".join(p.read_bytes() for p in self.home.rglob("*") if p.is_file())


def main():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        private, public = make_update.new_key(root / "key", passphrase=False)
        check("signing key readable by its owner only", stat.S_IMODE(private.stat().st_mode) & 0o077 == 0)
        _, image = build_mac.build(root / "out", str(public), customer=True)
        mount = root / "mount"
        mount.mkdir()
        subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-readonly", "-mountpoint",
                        str(mount), str(image)], check=True)
        try:
            subprocess.run(["cp", "-R", str(mount / "NOVA.app"), str(root / "NOVA.app")], check=True)
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], check=True)
        app = root / "NOVA.app"
        inside = [p for p in app.rglob("*") if p.is_file()]
        content = b"".join(p.read_bytes() for p in inside)
        check("no private key inside the app", private.read_bytes()[40:200] not in content
              and not any(p.suffix == ".pem" for p in inside))
        program = b"".join(p.read_bytes() for p in (app / "Contents" / "Resources" / "app").rglob("*")
                           if p.is_file())
        check("the program never contacts GitHub", b"github.com" not in program)
        check("privacy, support and notices included", all(
            (app / "Contents" / "Resources" / n).is_file()
            for n in ("PRIVACY.md", "SUPPORT.md", "THIRD-PARTY-NOTICES.md")))

        first = Customer(app, root / "first", 8861)
        try:
            check("clean install starts", first.start())
            check("customer edition", first.call("/api/version")[1].get("customer") is True)
            check("locked down before a passcode", first.call("/api/tasks")[0] == 403)
            check("passcode set", first.call("/api/setup/passcode", {"passcode": PASS})[0] == 200)
            first.call("/api/tasks", {"title": "first-customer-secret"})
            check("data encrypted on disk", b"first-customer-secret" not in first.disk())
            check("WhatsApp unavailable", first.call("/api/wa")[0] == 403)

            offered = root / "updates"
            offered.mkdir()
            updates.build(ROOT, offered / "good.novaupdate", "9.0.0", make_update.signer(private))
            other, _ = make_update.new_key(root / "other", passphrase=False)
            updates.build(ROOT, offered / "forged.novaupdate", "9.9.0", make_update.signer(other))
            body = {"without_backup": True}
            check("update signed by someone else refused", first.call(
                "/api/setup/update", dict(body, path=str(offered / "forged.novaupdate")))[0] != 200)
            check("signed update installs", first.call(
                "/api/setup/update", dict(body, path=str(offered / "good.novaupdate")))[0] == 200)
            check("new version runs with data intact, still customer edition",
                  first.restart() and first.version() == "9.0.0"
                  and "first-customer-secret" in first.titles()
                  and first.call("/api/version")[1].get("customer") is True)
            first.call("/api/setup/goback", {})
            check("rolls back with data intact", first.restart() and first.version() == __version__
                  and "first-customer-secret" in first.titles())

            saved = root / "backups"
            saved.mkdir()
            recovery = first.call("/api/backup/newkey", {})[1].get("key", "")
            first.call("/api/backup/confirmkey", {"ending": recovery.split("-")[-1]})
            first.call("/api/backup/settings", {"folder": str(saved), "schedule": "off", "time": "20:00",
                                                "keep": 5, "documents": False, "messages": False})
            check("backup made", first.call("/api/backup/run", {})[0] == 200)
            files = [p for p in saved.rglob("*") if p.is_file()]
            check("backup file is encrypted", len(files) == 1
                  and b"first-customer-secret" not in files[0].read_bytes())
        finally:
            first.stop()

        second = Customer(app, root / "second", 8862)
        try:
            check("second clean install starts empty", second.start()
                  and second.call("/api/setup/passcode", {"passcode": PASS})[0] == 200
                  and second.titles() == [])
            wrong = second.call("/api/backup/newkey", {})[1].get("key", "")
            check("backup refuses the wrong recovery key",
                  second.call("/api/backup/check", {"path": str(files[0]), "key": wrong})[0] != 200)
            check("backup accepted with its recovery key",
                  second.call("/api/backup/check", {"path": str(files[0]), "key": recovery})[0] == 200)
            check("restore never sits unencrypted", b"first-customer-secret" not in second.disk())
            second.call("/api/backup/apply", {})
            check("restored on a new installation after restart", second.restart()
                  and "first-customer-secret" in second.titles())
            check("restored data is encrypted", b"first-customer-secret" not in second.disk())
        finally:
            second.stop()
        # The same passcode, different keys: one customer's file is useless to another.
        stolen = (root / "first" / "data" / "tasks" / "tasks.json").read_bytes()
        (root / "second" / "data" / "tasks").mkdir(parents=True, exist_ok=True)
        (root / "second" / "data" / "tasks" / "tasks.json").write_bytes(stolen)
        try:
            second.start()
            second.call("/api/auth/login", {"passcode": PASS})
            check("another customer's file cannot be opened", "first-customer-secret" not in second.titles())
        finally:
            second.stop()
    print("%d/%d passed" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
