"""Runs NOVA's own WhatsApp bridge, so no Terminal is needed (Personal edition only).

Only the program shipped inside NOVA is run, only in NOVA's own account folders, and only after the
account was added with the risk box, passcode and typed words. Its output is thrown away because the
bridge prints message text. Pairing progress comes back through two small files: a status file and the
QR picture. A bridge somebody else started is never stopped unless you press the button that says so.
"""
import json
import os
import secrets
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

from .auth import write_private

NAME = "nova-whatsapp-bridge"
FIRST_PORT = 18081
STOPPED_FOR_GOOD = ("expired", "logged_out", "error")  # restarting would not help without you


def bundled_program():
    chosen = os.environ.get("NOVA_BRIDGE_PROGRAM")
    # In the app this file is Resources/app/nova/warunner.py and the bridge is Resources/bridge/.
    return Path(chosen) if chosen else Path(__file__).resolve().parents[2] / "bridge" / NAME


def port_free(port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def bridges_in(folder):
    """Process ids of bridge programs whose working folder is this account folder."""
    found = []
    try:
        listing = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True, timeout=10).stdout
        for line in listing.splitlines():
            pid, _, command = line.strip().partition(" ")
            if Path(command.strip()).name != NAME:
                continue
            where = subprocess.run(["/usr/sbin/lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"],
                                   capture_output=True, text=True, timeout=10).stdout
            if any(row[1:] == os.path.realpath(str(folder)) for row in where.splitlines() if row.startswith("n")):
                found.append(int(pid))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return found


class Runner:
    def __init__(self, registry, program=None, popen=subprocess.Popen, others=bridges_in,
                 kill=os.kill, notify=None):
        self.registry, self.popen, self.others, self.kill = registry, popen, others, kill
        self.program = Path(program) if program else bundled_program()
        self.notify = notify or (lambda *a: False)
        self.lock = threading.RLock()
        self.children, self.tokens, self.retry, self.told = {}, {}, {}, set()
        self.closed = threading.Event()

    def available(self):
        return self.program.is_file() and os.access(str(self.program), os.X_OK)

    def token(self, slot):
        return self.tokens.get(slot)

    def running(self, slot):
        child = self.children.get(slot)
        return bool(child) and child.poll() is None

    def _file(self, slot, name):
        return self.registry.folder(slot) / name

    def qr_file(self, slot):
        path = self._file(slot, "nova-qr.png")
        return path if self.running(slot) and path.is_file() else None

    def _status(self, slot):
        try:
            saved = json.loads(self._file(slot, "nova-status.json").read_text(encoding="utf-8"))
            return str(saved.get("state") or ""), str(saved.get("detail") or "")[:200]
        except (OSError, ValueError, AttributeError):
            return "", ""

    def _mine(self, slot):
        """The process a previous run of NOVA left behind, if it is still there."""
        try:
            return int(self._file(slot, "nova-bridge.pid").read_text(encoding="ascii"))
        except (OSError, ValueError):
            return None

    def older(self, slot):
        """Bridges working in this account's folder that NOVA did not start (from Terminal, say)."""
        child = self.children.get(slot)
        return [p for p in self.others(self.registry.folder(slot))
                if not (child and p == child.pid) and p != self._mine(slot)]

    def state(self, slot, look_for_older=True):
        running = self.running(slot)
        state, detail = self._status(slot)
        if not running and state not in STOPPED_FOR_GOOD:
            state, detail = "off", ""
        older = bool(look_for_older and not running and self.older(slot))
        return {"running": running, "state": "older" if older else state or "starting", "detail": detail,
                "qr": state == "waiting_qr" and self.qr_file(slot) is not None,
                "code": detail if state == "pair_code" else ""}

    def _end(self, pid):
        try:
            self.kill(pid, signal.SIGTERM)
        except OSError:
            return
        end = time.time() + 8
        while time.time() < end:
            try:
                self.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.2)

    def _port(self, slot):
        saved = self.registry.load()
        taken = {v["port"] for k, v in saved.items() if k != slot}
        current = saved[slot]["port"]
        for port in [current] + list(range(FIRST_PORT, FIRST_PORT + 200)):
            if port != 8080 and port not in taken and port_free(port):
                return port
        raise OSError("No free port for the bridge.")

    def start(self, slot, number="", replace=False):
        """Start (or restart) one account's bridge. Returns "" or why it could not."""
        with self.lock:
            if slot not in self.registry.load():
                return "Add this account first."
            if not self.available():
                return "This copy of NOVA has no WhatsApp bridge inside it. Install the latest Personal edition."
            if self.older(slot) and not replace:
                return "older"
            self._stop_process(slot)
            mine = self._mine(slot)
            stale = self.others(self.registry.folder(slot))
            for pid in stale:
                if replace or pid == mine:
                    self._end(pid)
            folder = self.registry.folder(slot)
            folder.mkdir(parents=True, exist_ok=True)
            os.chmod(str(folder), 0o700)
            for name in ("nova-status.json", "nova-qr.png"):
                self._remove(folder / name)
            saved = self.registry.load()
            port = self._port(slot)
            saved[slot].update(port=port, run=True)
            self.registry.save(saved)
            self.tokens[slot] = secrets.token_urlsafe(32)
            environment = {"HOME": os.environ.get("HOME", ""), "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                           "NOVA_BRIDGE_PORT": str(port), "NOVA_BRIDGE_TOKEN": self.tokens[slot],
                           "NOVA_STATUS_FILE": str(folder / "nova-status.json"),
                           "NOVA_QR_FILE": str(folder / "nova-qr.png")}
            if number:
                environment["NOVA_PAIR_NUMBER"] = number
            try:
                child = self.popen([str(self.program)], cwd=str(folder), env=environment, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return "The bridge could not be started."
            self.children[slot] = child
            write_private(folder / "nova-bridge.pid", str(child.pid).encode())
            self.told.discard(slot)
            return ""

    @staticmethod
    def _remove(path):
        try:
            path.unlink()
        except OSError:
            pass

    def _stop_process(self, slot):
        child = self.children.pop(slot, None)
        if not child:
            return
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
        self._remove(self._file(slot, "nova-qr.png"))
        self._remove(self._file(slot, "nova-bridge.pid"))

    def stop(self, slot):
        """Disconnect and stay disconnected. The link to your phone is kept for next time."""
        with self.lock:
            saved = self.registry.load()
            if slot in saved and saved[slot].pop("run", None):
                self.registry.save(saved)
            self._stop_process(slot)
            self.retry.pop(slot, None)
            self._remove(self._file(slot, "nova-status.json"))

    def close(self):
        """NOVA is quitting: stop its bridges, keeping which ones to start next time."""
        self.closed.set()
        with self.lock:
            for slot in list(self.children):
                self._stop_process(slot)

    def tend(self, now=None):
        """Reconnect: restart a bridge that stopped by itself, a little later each time it fails."""
        now = time.time() if now is None else now
        with self.lock:
            if self.closed.is_set():
                return
            for slot, info in self.registry.load().items():
                if not info.get("run"):
                    continue
                state, _ = self._status(slot)
                if state == "logged_out" and slot not in self.told:
                    self.told.add(slot)
                    self.notify("NOVA · WhatsApp", "An account was unlinked", "Open NOVA and press Reconnect.")
                if self.running(slot):
                    if state == "connected":
                        self.retry.pop(slot, None)
                    continue
                if state in STOPPED_FOR_GOOD:
                    continue
                wait, after = self.retry.get(slot, (0, 0))
                if now < after:
                    continue
                wait = min(max(wait * 2, 15), 600)
                self.retry[slot] = (wait, now + wait)
                if not self.older(slot):
                    self.start(slot)

    def run(self, interval=10):
        def loop():
            while not self.closed.is_set():
                try:
                    self.tend()
                except Exception as err:  # a bad tick must not end reconnecting
                    print("WhatsApp connector: %s" % type(err).__name__, flush=True)
                self.closed.wait(interval)
        threading.Thread(target=loop, daemon=True).start()
