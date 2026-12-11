"""The first-launch setup screen: check the computer, get the model, set a passcode,
choose where things go, and manage updates. Each step is something you press; nothing is
downloaded, copied or installed by itself.
"""
import json
import os
import platform
import plistlib
import shutil
import threading
import urllib.request
from pathlib import Path

from . import __version__, config, migrate, platforms, vault, start, sysmon, updates
from .auth import AuthError, write_private

GB = 1024 ** 3
DOWNLOAD_GB = {"qwen3.5:4b": 4.0, "qwen3.5:9b": 7.6}
NEEDS_GB = {"qwen3.5:4b": 8, "qwen3.5:9b": 16}  # memory
LOGIN_LABEL = "local.nova.app"
OLLAMA_PAGE = "https://ollama.com/download"


class SetupError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _check(name, state, detail, fix=""):
    return {"name": name, "state": state, "detail": detail, "fix": fix}


def computer_checks(machine=None, release=None, memory=None, free=None, system=None):
    """Hardware, operating system and storage. state: ok, warning or problem."""
    system = system or platforms.system()
    found = []
    if system == "mac":
        machine = machine or platform.machine()
        found.append(_check("Processor", "ok", "Apple Silicon") if machine == "arm64" else
                     _check("Processor", "warning", "Intel Mac: untested, and replies will be slow."))
        release = release or platform.mac_ver()[0]
        major = int((release or "0").split(".")[0] or 0)
        found.append(_check("macOS", "ok", release) if major >= 14 else
                     _check("macOS", "problem", "%s is too old for Ollama." % release,
                            "Update to macOS 14 or newer."))
    else:
        found.append(_check("System", "warning", "NOVA has not been tested on this system."))
    if memory is None:
        memory = sysmon.current().device()["memory_bytes"]
    if memory:
        size = round(memory / GB)
        found.append(_check("Memory", "ok" if size >= 16 else "warning" if size >= 8 else "problem",
                            "%d GB" % size, "" if size >= 16 else
                            "Use the smaller model and close other large apps." if size >= 8 else
                            "NOVA needs at least 8 GB."))
    if free is None:
        place = config.HOME if config.HOME.exists() else Path.home()
        free = shutil.disk_usage(str(place)).free
    found.append(_check("Free space", "ok" if free >= 10 * GB else "warning" if free >= 5 * GB else "problem",
                        "%.0f GB free" % (free / GB), "" if free >= 10 * GB else
                        "Free some space: the model needs 4 GB, and room to work."))
    return found


class Setup:
    def __init__(self, engine, auth, home=None, data=None, launch_agents=None, app_path=None):
        self.engine, self.auth = engine, auth
        self.home = Path(home or config.HOME)
        self.data = Path(data or config.DATA_DIR)
        self.agents = Path(launch_agents or os.environ.get("NOVA_LAUNCH_AGENTS")
                           or Path.home() / "Library" / "LaunchAgents")
        self.app_path = app_path or os.environ.get("NOVA_APP_PATH", "")
        self.lock = threading.Lock()
        self.download = {"model": "", "status": "", "done": 0, "total": 0, "error": "", "active": False}
        self.ollama = None  # a process, only if this screen started it

    # --- settings ---
    def _settings(self):
        try:
            return json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _set(self, **changes):
        write_private(self.home / "settings.json", json.dumps(dict(self._settings(), **changes)).encode())

    def status(self):
        installed_models = self.engine.models()
        names = [m["name"] for m in installed_models["installed"]] if installed_models else []
        program = platforms.find_ollama()
        if installed_models is not None:
            ollama = _check("Ollama", "ok", "Running")
        elif program:
            ollama = _check("Ollama", "warning", "Installed but not running.", "Press Start Ollama.")
        else:
            ollama = _check("Ollama", "problem", "Not installed. It runs the AI model on this computer.",
                            "Download it, open it once, then press Check again.")
        return {
            "installed_app": config.INSTALLED, "done": bool(self._settings().get("setup_done")),
            "version": __version__, "checks": computer_checks() + [ollama],
            "ollama": {"installed": bool(program) or installed_models is not None,
                       "running": installed_models is not None, "download_page": OLLAMA_PAGE},
            "models": [{"name": m, "installed": m in names, "selected": m == self.engine.model,
                        "gigabytes": DOWNLOAD_GB[m], "memory": NEEDS_GB[m]} for m in config.MODELS],
            "download": dict(self.download),
            "customer": config.CUSTOMER,
            "passcode": self.auth.configured(),
            "encrypted": vault.is_on(self.data),
            "folder": str(self.home),
            "empty": migrate.is_empty(self.data),
            "migration": {"pending": (migrate.pending(self.home) or {}).get("action"),
                          "last": migrate.last(self.home)},
            "startup": {"available": platforms.is_mac() and bool(self.app_path),
                        "on": (self.agents / (LOGIN_LABEL + ".plist")).exists()},
            "updates": self._updates(),
        }

    def _updates(self):
        key, folder = updates.public_key(), self._settings().get("update_folder", "")
        possible = key is not None and config.INSTALLED
        newer = ""
        if possible and folder and os.path.isdir(folder):
            # Only a file signed with the key built into this app is ever mentioned.
            newer = next((u["version"] for u in updates.available(folder, key) if u["newer"]), "")
        return {"possible": possible, "state": updates.state(self.home), "folder": folder, "newer": newer}

    # --- Ollama and the model ---
    def start_ollama(self):
        try:
            started = start.start_ollama()
        except SystemExit as problem:
            raise SetupError(str(problem), 502)
        self.ollama = started or self.ollama

    def stop(self):
        if self.ollama is not None:
            self.ollama.terminate()

    def choose_model(self, model):
        if model not in config.MODELS:
            raise SetupError("Choose one of the two Qwen models.")
        self._set(model=model)
        self.engine.model = model

    def pull(self, model):
        """Download a model through Ollama, in the background."""
        if model not in config.MODELS:
            raise SetupError("Choose one of the two Qwen models.")
        free = shutil.disk_usage(str(Path.home())).free
        if free < (DOWNLOAD_GB[model] + 2) * GB:
            raise SetupError("Not enough free space: this model needs about %.0f GB." % DOWNLOAD_GB[model])
        with self.lock:
            if self.download["active"]:
                raise SetupError("A download is already running.", 409)
            self.download = {"model": model, "status": "Starting", "done": 0, "total": 0,
                             "error": "", "active": True}
        threading.Thread(target=self._pull, args=(model,), daemon=True).start()

    def _open_pull(self, model):
        request = urllib.request.Request(
            self.engine.base_url + "/api/pull", data=json.dumps({"model": model}).encode(),
            headers={"Content-Type": "application/json"})
        # No proxy: this only ever talks to Ollama on this computer.
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=600)

    def _pull(self, model):
        error, finished = "", False
        try:
            with self._open_pull(model) as response:
                for line in response:
                    event = json.loads(line)
                    if event.get("error"):
                        error = str(event["error"])[:200]
                        break
                    finished = event.get("status") == "success"
                    self.download.update(status=str(event.get("status", ""))[:80],
                                         done=int(event.get("completed") or 0),
                                         total=int(event.get("total") or 0))
        except (OSError, ValueError, TypeError, AttributeError):
            error = "The download stopped."
        if not error and not finished:
            error = "The download did not finish."
        if error:
            error += " Check your internet connection and press Download again; it carries on where it stopped."
        self.download.update(active=False, error=error, status="" if error else "Downloaded")
        if not error:
            self.choose_model(model)

    # --- passcode ---
    def set_passcode(self, passcode):
        if self.auth.configured():
            raise SetupError("A passcode is already set.", 409)
        try:
            self.auth.set_passcode(passcode)
            return self.auth.login(passcode)
        except AuthError as err:
            raise SetupError(str(err), err.code)

    # --- start at login ---
    def start_at_login(self, on):
        path = self.agents / (LOGIN_LABEL + ".plist")
        if on is not True:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return
        if not platforms.is_mac() or not self.app_path:
            raise SetupError("Starting at login is only available in the installed Mac app.", 409)
        if self.app_path.startswith("/Volumes/"):
            raise SetupError("First drag NOVA into your Applications folder, and open it from there.", 409)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps({
            "Label": LOGIN_LABEL, "RunAtLoad": True,
            "ProgramArguments": platforms.open_in_background(self.app_path)}))

    # --- updates ---
    def find_updates(self, folder):
        text = folder.strip() if isinstance(folder, str) else ""
        if not text or not os.path.isdir(os.path.expanduser(text)):
            raise SetupError("Choose the folder that holds the update file.")
        folder = os.path.realpath(os.path.expanduser(text))
        self._set(update_folder=folder)
        return updates.available(folder, updates.public_key())

    def install_update(self, path):
        if not config.INSTALLED:
            raise SetupError("Updates apply to the installed app. This NOVA runs from its source folder.", 409)
        return updates.install(str(path), self.home, updates.public_key())


def handle(setup, operation, body):
    if operation == "status":
        return setup.status()
    if operation == "ollama":
        setup.start_ollama()
    elif operation == "model":
        setup.choose_model(body.get("model"))
    elif operation == "pull":
        setup.pull(body.get("model"))
    elif operation == "inspect":
        return migrate.inspect(body.get("folder"), setup.home)
    elif operation == "migrate":
        return migrate.prepare(body.get("folder"), setup.home, setup.data, body.get("passcode"),
                               body.get("approved"))
    elif operation == "undomigrate":
        migrate.request_undo(setup.home)
    elif operation == "startup":
        setup.start_at_login(body.get("on"))
    elif operation == "findupdates":
        return {"updates": setup.find_updates(body.get("folder"))}
    elif operation == "update":
        return {"version": setup.install_update(body.get("path"))}
    elif operation == "goback":
        updates.go_back(setup.home)
    elif operation == "finish":
        setup._set(setup_done=True)
    else:
        raise SetupError("Not found.", 404)
    return {"ok": True}
