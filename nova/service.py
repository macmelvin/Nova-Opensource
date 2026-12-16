"""Run NOVA as a background service on a Mac that stays on.

  python3 -m nova.service install [--port 8830] [--ollama-port 11435]
                                      write the service file; starts nothing
  python3 -m nova.service start | stop | status
  python3 -m nova.service uninstall   remove the service; your data stays
  python3 -m nova.service run         what the service itself runs

Set NOVA_HOME to choose where this NOVA keeps its data. The service is a user LaunchAgent:
no administrator rights, and it runs only while you are logged in. No passcode or key is
ever stored: after every restart NOVA is locked until you sign in.
"""
import json
import os
import plistlib
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from . import config, platforms
from .auth import write_private
from .device import _lock_file

BUNDLED = Path(__file__).resolve().parent.parent
LABEL = os.environ.get("NOVA_SERVICE_LABEL", "local.nova.service")
RESTART = 75  # NOVA asks to be started again (update, restore)
LOG_LIMIT = 5 * 1024 * 1024
DEFAULTS = {"port": 8830, "ollama_port": 11435, "keep_alive": "30m"}


def home():
    """The same place the installed app uses, unless NOVA_HOME says otherwise."""
    return Path(os.environ.get("NOVA_HOME") or Path.home() / "Library" / "Application Support" / "NOVA")


def agents():
    return Path(os.environ.get("NOVA_LAUNCH_AGENTS") or Path.home() / "Library" / "LaunchAgents")


def settings(folder):
    try:
        saved = json.loads((folder / "service.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return dict(DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS})


def port_busy(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def answers(port, timeout=10):
    try:
        with build_opener(ProxyHandler({})).open("http://127.0.0.1:%d/api/version" % port,
                                                 timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def trim(path, limit=LOG_LIMIT):
    """Keep one older copy, so logs can't fill the disk of a computer nobody watches."""
    try:
        if path.stat().st_size > limit:
            write_private(path.with_suffix(".log.1"), path.read_bytes()[-limit:])
            os.truncate(str(path), 0)
    except OSError:
        pass


def alone(folder):
    """A lock held for as long as this supervisor lives. None if another one has it."""
    handle = os.open(str(folder / "service.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        _lock_file(handle)
    except OSError:
        os.close(handle)
        return None
    return handle


class Supervisor:
    """Starts NOVA, notices when it stops or hangs, and starts it again, more slowly if
    it keeps failing. It never signs in to NOVA and never touches your data."""

    def __init__(self, folder, command=None, interval=30, grace=90, first_wait=2, longest_wait=300,
                 model_server=None):
        self.folder = Path(folder)
        self.options = settings(self.folder)
        self.port = self.options["port"]
        self.command = command or [sys.executable, "-B", "-m", "nova.boot"]
        self.interval, self.grace = interval, grace
        self.first_wait, self.longest_wait = first_wait, longest_wait
        self.stopping = threading.Event()
        self.child = None
        self.restarts = 0
        # The model server program, if this supervisor should keep one running.
        self.model_server, self.ollama = model_server, None

    def report(self, state, problem=""):
        write_private(self.folder / "service-status.json", json.dumps({
            "state": state, "problem": problem, "port": self.port, "restarts": self.restarts,
            "since": time.strftime("%Y-%m-%d %H:%M:%S")}).encode())
        print("%s %s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), state, problem), flush=True)

    def environment(self):
        found = dict(os.environ, NOVA_HOME=str(self.folder), NOVA_PORT=str(self.port),
                     NOVA_OLLAMA_URL="http://127.0.0.1:%d" % self.options["ollama_port"],
                     NOVA_KEEP_ALIVE=str(self.options["keep_alive"]),
                     NOVA_APP="1", NOVA_SERVICE="1", NOVA_OPEN="0",
                     PYTHONPATH=str(BUNDLED), PYTHONDONTWRITEBYTECODE="1")
        key = BUNDLED.parent / "update_key.json"  # inside NOVA.app
        if key.exists():
            found.setdefault("NOVA_UPDATE_KEY", str(key))
        return found

    def tend_model_server(self):
        """Start NOVA's own model server, or start it again if it died. Restarting only it
        leaves NOVA running and unlocked. One started by someone else is left alone."""
        port = self.options["ollama_port"]
        if not self.model_server or port_busy(port):
            return
        if self.ollama is not None and self.ollama.poll() is None:
            return  # still starting
        logs = self.folder / "logs"
        logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        out = os.open(str(logs / "ollama.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            # Sharing a computer: one model loaded, one reply at a time.
            self.ollama = subprocess.Popen(
                [self.model_server, "serve"], stdout=out, stderr=out,
                env=dict(os.environ, OLLAMA_HOST="127.0.0.1:%d" % port, OLLAMA_NO_CLOUD="1",
                         OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NUM_PARALLEL="1"))
        finally:
            os.close(out)
        for _ in range(30):
            if port_busy(port) or self.stopping.wait(0.5):
                break

    def launch(self):
        logs = self.folder / "logs"
        logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        out = os.open(str(logs / "nova.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            self.child = subprocess.Popen(self.command, env=self.environment(), cwd=str(BUNDLED),
                                          stdout=out, stderr=out)
        finally:
            os.close(out)

    def end_child(self, wait=30, child=None):
        child = child or self.child
        if child is None or child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(wait)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

    def watch(self):
        """Wait until NOVA stops, hangs or we are told to stop. Returns what happened."""
        started, healthy, misses = time.time(), False, 0
        while not self.stopping.is_set():
            if self.child.poll() is not None:
                return self.child.returncode
            if answers(self.port, timeout=max(2, min(10, self.interval))):
                if not healthy:
                    healthy = True
                    self.report("running")
                misses = 0
            elif healthy or time.time() - started > self.grace:
                misses += 1
                if misses >= 3:
                    self.report("restarting", "NOVA stopped answering.")
                    self.end_child(10)
                    return "hung"
            self.tend_model_server()
            for name in ("nova.log", "ollama.log"):
                trim(self.folder / "logs" / name)
            self.stopping.wait(self.interval if healthy else min(1, self.interval))
        return None

    def run(self):
        wait = self.first_wait
        try:
            while not self.stopping.is_set():
                if port_busy(self.port):
                    # Someone else's program, or a NOVA you started by hand. Leave it alone.
                    self.report("waiting", "Port %d is in use by another program." % self.port)
                    self.stopping.wait(self.interval)
                    continue
                self.report("starting")
                self.tend_model_server()
                began = time.time()
                self.launch()
                ended = self.watch()
                if self.stopping.is_set():
                    break
                self.restarts += 1
                if ended == RESTART:
                    continue
                if time.time() - began > 600:
                    wait = self.first_wait
                self.report("restarting", "NOVA stopped (%s). Trying again in %d s." % (ended, wait))
                self.stopping.wait(wait)
                wait = min(wait * 2, self.longest_wait)
        finally:
            self.end_child()
            if self.ollama is not None:
                self.end_child(10, self.ollama)
            self.report("stopped")


def run(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(str(folder), 0o700)
    lock = alone(folder)
    if lock is None:
        print("A NOVA service is already running for %s." % folder)
        return 0  # not a crash: launchd should not keep retrying
    program = platforms.find_ollama()
    if not program:
        print("Ollama is not installed: https://ollama.com/download. NOVA runs without the model.")
    supervisor = Supervisor(folder, interval=float(os.environ.get("NOVA_SERVICE_INTERVAL", "30")),
                            model_server=program)
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: supervisor.stopping.set())
    try:
        supervisor.run()
    finally:
        os.close(lock)
    return 0


def plist(folder):
    log = str(folder / "logs" / "service.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-B", "-m", "nova.service", "run"],
        "EnvironmentVariables": {"NOVA_HOME": str(folder), "PYTHONPATH": str(BUNDLED),
                                 "NOVA_SERVICE_LABEL": LABEL},
        "WorkingDirectory": str(BUNDLED),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},  # restart after a crash, not after "stop"
        "ThrottleInterval": 30,
        "ExitTimeOut": 45,
        "Nice": 5,  # other work on this computer goes first
        "StandardOutPath": log, "StandardErrorPath": log,
    }


def install(folder, port, ollama_port):
    for number in (port, ollama_port):
        if not 1024 <= number <= 65535:
            raise SystemExit("Ports must be between 1024 and 65535. Nothing changed.")
    if port == ollama_port:
        raise SystemExit("NOVA and Ollama need different ports. Nothing changed.")
    (folder / "logs").mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(str(folder), 0o700)
    write_private(folder / "service.json",
                  json.dumps(dict(settings(folder), port=port, ollama_port=ollama_port)).encode())
    target = agents() / (LABEL + ".plist")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plistlib.dumps(plist(folder)))
    return target


def launchctl(*args):
    return subprocess.run(["launchctl"] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def status(folder):
    try:
        saved = json.loads((folder / "service-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {"state": "never started", "problem": "", "restarts": 0}
    options = settings(folder)
    lock = alone(folder) if folder.exists() else None
    if lock is not None:
        os.close(lock)
    supervised = folder.exists() and lock is None
    if not supervised and saved["state"] not in ("stopped", "never started"):
        saved["state"] = "not running"
    return dict(saved, supervised=supervised, port=options["port"],
                answering=answers(options["port"], 3),
                model_server=port_busy(options["ollama_port"]))


def main(argv=None):
    os.umask(0o077)
    args = list(sys.argv[1:] if argv is None else argv)
    command = args.pop(0) if args else ""
    folder = home()
    if command == "run" and not args:
        return run(folder)
    if not platforms.is_mac():
        raise SystemExit("The background service is only available on macOS.")
    target = agents() / (LABEL + ".plist")
    if command == "install":
        numbers = settings(folder)
        while len(args) >= 2 and args[0] in ("--port", "--ollama-port") and args[1].isdigit():
            numbers["port" if args[0] == "--port" else "ollama_port"] = int(args[1])
            args = args[2:]
        if args:
            raise SystemExit(__doc__)
        install(folder, numbers["port"], numbers["ollama_port"])
        print("Service file written: %s\nData: %s\nNOVA port %d, model server port %d.\n"
              "Nothing has been started. To start it:  python3 -m nova.service start"
              % (target, folder, numbers["port"], numbers["ollama_port"]))
    elif command == "start" and not args:
        if not target.exists():
            raise SystemExit("Install the service first.")
        done = launchctl("bootstrap", "gui/%d" % os.getuid(), str(target))
        if done.returncode:
            raise SystemExit("macOS did not start it: %s" % done.stderr.decode(errors="replace").strip())
        print("Started. Check with:  python3 -m nova.service status")
    elif command == "stop" and not args:
        done = launchctl("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
        print("Stopped." if not done.returncode else "It was not running.")
    elif command == "status" and not args:
        found = status(folder)
        print("Service: %s%s\nAnswering on port %d: %s\nModel server: %s\nRestarts since it started: %s"
              % (found["state"], " (%s)" % found["problem"] if found["problem"] else "", found["port"],
                 "yes" if found["answering"] else "no", "up" if found["model_server"] else "down",
                 found["restarts"]))
        return 0 if found["answering"] else 1
    elif command == "uninstall" and not args:
        launchctl("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        print("Service removed. Your data is still in %s" % folder)
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
