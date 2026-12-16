"""System health: is NOVA, the model and each integration working, and is the computer coping.

Worked out by code, only when the screen asks. Nothing runs in the background, nothing is
repaired or restarted, and checking never contacts an outside service unless you press
"Test connections".

The diagnostic report is built from a fixed list of numbers and NOVA's own words. Names,
paths, error messages and anything from your data are never copied into it.
"""
import json
import statistics
import threading
import time

from . import config, sysmon
from .auth import write_private
from .tasks import is_overdue
from .when import now_sg
from . import platforms

OK, DEGRADED, DOWN, DEMO, UNSET, UNTESTED = (
    "operational", "degraded", "unavailable", "demo", "unconfigured", "untested")
LABELS = {OK: "Operational", DEGRADED: "Degraded", DOWN: "Unavailable", DEMO: "Demo only",
          UNSET: "Not set up", UNTESTED: "Not tested yet"}

# name: (default, lowest, highest, what it means)
THRESHOLDS = {
    "disk_free_gb": (15, 1, 1000, "Warn when free disk space is below (GB)"),
    "swap_gb": (4, 1, 64, "Warn when swap in use is above (GB)"),
    "cpu_percent": (90, 20, 100, "Warn when the processor is busier than (%)"),
    "reply_seconds": (20, 3, 600, "Warn when a typical reply takes longer than (seconds)"),
}
SLOW_LOOP = 150  # seconds without a heartbeat before a background loop counts as stuck
CACHE_SECONDS = 5
GB = 1024 ** 3


class HealthError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _service(identifier, name, state, summary, advice=""):
    return {"id": identifier, "name": name, "state": state, "label": LABELS[state],
            "summary": summary, "advice": advice}


def _plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


class Health:
    def __init__(self, server, monitor=None, clock=time.time):
        self.server = server
        self.monitor = monitor or sysmon.current()
        self.clock = clock
        self.started = clock()
        self.path = server.store.directory / "health.json"
        self.connections = {}  # "email"/"calendar" -> (state, summary, time), after a test
        self.lock = threading.Lock()
        self._cached = (0, None)

    # --- settings ------------------------------------------------------------
    def thresholds(self):
        found = {k: v[0] for k, v in THRESHOLDS.items()}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            for name, (_, low, high, _) in THRESHOLDS.items():
                if type(saved.get(name)) is int and low <= saved[name] <= high:
                    found[name] = saved[name]
        except (OSError, ValueError, AttributeError):
            pass  # a damaged file means the defaults
        return found

    def set_thresholds(self, values):
        if not isinstance(values, dict) or not values or set(values) - set(THRESHOLDS):
            raise HealthError("Choose from the listed warnings.")
        for name, value in values.items():
            _, low, high, label = THRESHOLDS[name]
            if type(value) is not int or not low <= value <= high:
                raise HealthError("%s: use a whole number from %d to %d." % (label, low, high))
        write_private(self.path, json.dumps(dict(self.thresholds(), **values)).encode())
        self._cached = (0, None)
        return self.thresholds()

    # --- the computer and the model -----------------------------------------
    def resources(self):
        m = self.monitor
        found = {"cpu_percent": m.cpu_percent(), "load_average": m.load_average(),
                 "memory": m.memory(), "swap": m.swap(),
                 "disk": m.disk(self.server.store.directory)}
        found.update(m.processes())
        return found

    def model(self):
        engine = self.server.engine
        try:
            status = engine.status()
        except Exception:
            status = {"ready": False, "detail": "The model server could not be checked."}
        models = engine.models() if hasattr(engine, "models") else None
        recent = list(getattr(engine, "recent", ()))
        good = [r for r in recent if r["ok"]]
        speeds = [r["tokens_per_second"] for r in good if r.get("tokens_per_second")]
        return {
            "selected": config.MODEL, "ready": bool(status.get("ready")),
            "reachable": models is not None or bool(status.get("ready")),
            "detail": str(status.get("detail", "")),
            "installed": models["installed"] if models else [],
            "loaded": models["loaded"] if models else [],
            "latency": {
                "replies": len(good), "failures": len(recent) - len(good),
                "median_seconds": round(statistics.median(r["seconds"] for r in good), 1) if good else None,
                "last_seconds": good[-1]["seconds"] if good else None,
                "tokens_per_second": round(statistics.median(speeds), 1) if speeds else None,
            },
        }

    def test_model(self):
        """One tiny request, only when you press the button."""
        started = self.clock()
        self.server.engine.complete_json(
            [{"role": "user", "content": "Reply with {\"ok\": true}."}],
            {"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}})
        self._cached = (0, None)
        return {"seconds": round(self.clock() - started, 1)}

    def test_connections(self):
        """Read once from calendar and email, to see whether they answer. Nothing is kept."""
        stamp = now_sg().strftime("%H:%M")
        try:
            self.server.calendar.agenda(1)
            self.connections["calendar"] = (OK, "Answered at %s." % stamp)
        except Exception:
            self.connections["calendar"] = (DOWN, "Did not answer at %s." % stamp)
        try:
            accounts = self.server.mail.overview()["accounts"]
            failed = sum(bool(a["error"]) for a in accounts)
            self.connections["email"] = (
                (OK, "All accounts answered at %s." % stamp) if not failed else
                (DOWN if failed == len(accounts) else DEGRADED,
                 "%d of %d accounts did not answer at %s." % (failed, len(accounts), stamp)))
        except Exception:
            self.connections["email"] = (DOWN, "Did not answer at %s." % stamp)
        self._cached = (0, None)
        return {"ok": True}

    # --- integrations ----------------------------------------------------------
    def _model_service(self, model):
        if model["ready"]:
            return _service("model", "Local AI model", OK, "%s is ready." % model["selected"])
        if not model["reachable"]:
            return _service("model", "Local AI model", DOWN, "Ollama is not answering.",
                            "Start NOVA with %s, or open Ollama. Tasks and calendar still work." % platforms.start_command())
        return _service("model", "Local AI model", DOWN, "%s is not installed." % model["selected"],
                        "Download it in Setup & updates › AI model.")

    def _tasks(self):
        tasks = self.server.tasks.list()
        now = now_sg()
        active = [t for t in tasks if t["status"] != "done"]
        overdue = sum(is_overdue(t, now) for t in active)
        return _service("tasks", "Tasks", OK, "%d open, %d overdue." % (len(active), overdue))

    def _reminders(self):
        scheduling, why = self.server.installation.scheduling()
        if not scheduling:
            return _service("reminders", "Reminders", UNSET, "Not run from here. " + why)
        last = getattr(self.server.tasks, "last_check", None)
        if last is None:
            return _service("reminders", "Reminders", DOWN, "The reminder check is not running.",
                            "Start NOVA with %s." % platforms.start_command())
        if self.clock() - last > SLOW_LOOP:
            return _service("reminders", "Reminders", DEGRADED, "The reminder check has stalled.",
                            "If the computer was asleep this clears by itself. Otherwise restart NOVA.")
        if self.server.tasks.check_failed:
            return _service("reminders", "Reminders", DEGRADED, "The last reminder check failed.",
                            "Open Tasks and look for an error, then restart NOVA.")
        return _service("reminders", "Reminders", OK, "Checking while NOVA is running.")

    def _automations(self):
        studio = self.server.studio
        flows = studio.overview()["workflows"]
        if not flows:
            return _service("automations", "Automations", UNSET, "No automations yet.",
                            "Add one from a template in Automations.")
        on = sum(f["on"] for f in flows)
        scheduling, why = self.server.installation.scheduling()
        if on and not scheduling:
            return _service("automations", "Automations", DEGRADED, "Scheduled runs are off here. " + why,
                            "To see or move ownership: python3 -m nova.device")
        troubled = sum(bool(f["problem"]) or bool(f["last"] and f["last"]["status"] in
                                                  ("failed", "interrupted")) for f in flows)
        if studio.last_tick is None or self.clock() - studio.last_tick > SLOW_LOOP + 300:
            state = DOWN if on else DEGRADED
            return _service("automations", "Automations", state, "The scheduler is not running.",
                            "Restart NOVA with %s." % platforms.start_command())
        if troubled:
            return _service("automations", "Automations", DEGRADED,
                            "%s need%s attention." % (_plural(troubled, "automation"),
                                                      "s" if troubled == 1 else ""),
                            "Open Automations to read why. Nothing is retried for you.")
        if on and studio.key is None:
            return _service("automations", "Automations", DEGRADED,
                            "Scheduled runs are waiting for you to sign in once.",
                            "Sign out and in again, or restart NOVA and unlock it.")
        if studio.scheduler_problem:
            return _service("automations", "Automations", DEGRADED, "The last scheduler check failed.",
                            "Restart NOVA. If it stays, export a diagnostic report.")
        return _service("automations", "Automations", OK,
                        "%s, %d switched on." % (_plural(len(flows), "automation"), on))

    def _brain(self):
        spaces = self.server.workspaces
        folders = files = missing = notes = 0
        for workspace in spaces.list():
            status = spaces.brain(workspace["id"]).status()
            folders += len(status["folders"])
            files += status["files"]
            missing += sum(f["missing"] for f in status["folders"])
            notes += self.server.notes.count(workspace["id"])
        if not folders and not notes:
            return _service("brain", "AI Brain", UNSET, "No folders or notes yet.",
                            "Add a folder in AI Brain.")
        summary = "%s, %s." % (_plural(files, "file"), _plural(notes, "note"))
        if missing:
            return _service("brain", "AI Brain", DEGRADED,
                            "%s cannot be found. %s" % (_plural(missing, "folder"), summary),
                            "Open AI Brain: reconnect the folder, or remove it.")
        return _service("brain", "AI Brain", OK, summary)

    def _mcp(self):
        overview = self.server.hub.overview()
        enabled = [s for s in overview["servers"] if s["enabled"]]
        if not enabled:
            return _service("mcp", "MCP tools", UNSET, "No tool server is switched on.",
                            "Turn one on in MCP tools.")
        latest = {}
        for entry in reversed(overview["history"]):
            latest[(entry["server"], entry["tool"])] = entry
        failed = sum(bool(e["error"]) for e in latest.values())
        stale = sum(bool(s["blocked"]) or not s["approved"] for s in enabled)
        if failed or stale:
            return _service("mcp", "MCP tools", DEGRADED,
                            "%s failed last time or need approval again." % _plural(failed + stale, "tool or server"),
                            "Open MCP tools and check the history.")
        if all(s["demo"] for s in enabled):
            return _service("mcp", "MCP tools", DEMO, "Only the built-in demo server is on.")
        return _service("mcp", "MCP tools", OK, "%s switched on." % _plural(len(enabled), "server"))

    def _connected(self, identifier, name, connector):
        if connector.synthetic:
            return _service(identifier, name, DEMO, "Made-up data. No real account is connected.")
        if identifier not in self.connections:
            return _service(identifier, name, UNTESTED, "Connected. Not tested since NOVA started.",
                            "Press Test connections.")
        state, summary = self.connections[identifier]
        advice = "" if state == OK else "Check your internet connection, then reconnect it in Setup & updates."
        return _service(identifier, name, state, summary, advice)

    def _inbox(self):
        if not self.server.auth.configured():
            return _service("inbox", "Smart Inbox", UNSET, "Needs a passcode.", "Set one in Setup & updates.")
        return _service("inbox", "Smart Inbox", OK, "Gathers from the services listed here.")

    def _whatsapp(self):
        if self.server.wa.connector.synthetic:
            return _service("whatsapp", "WhatsApp", DEMO, "Made-up messages. No real number is paired.")
        day = self.server.preferences.proof_on("whatsapp")
        if day:
            return _service("whatsapp", "WhatsApp", OK, "Linked and listing chats (last confirmed %s)." % day)
        return _service("whatsapp", "WhatsApp", UNTESTED, "A connector is set up.")

    def _remote(self):
        remote = self.server.remote
        status = remote.status()
        if not status["enabled"]:
            return _service("remote", "Remote access", UNSET, "Off. Only this computer can reach NOVA.")
        if not status["listening"]:
            return _service("remote", "Remote access", DOWN, "Switched on, but not listening.",
                            "Restart NOVA. To see why, run the command on the Remote access card in Settings.")
        return _service("remote", "Remote access", OK, "Encrypted. %s paired."
                        % _plural(len(status["devices"]), "device"))

    def _backup(self):
        found = self.server.backups.overview()
        if not found["confirmed"] or not found["settings"]["folder"]:
            return _service("backup", "Backup", UNSET, "Not set up. Your data exists only here.",
                            "Open Backup.")
        if found["last"] and found["last"]["status"] != "ok":
            return _service("backup", "Backup", DEGRADED, "The last backup failed.",
                            "Open Backup to read why.")
        if not found["last_ok"]:
            return _service("backup", "Backup", DEGRADED, "No backup made yet.", "Open Backup.")
        return _service("backup", "Backup", OK, "Last verified backup %s." % found["last_ok"]["time"])

    def _web(self):
        if not self.server.web.provider():
            return _service("web", "Web search", UNSET, "No search service is set up.")
        day = self.server.preferences.proof_on("web")
        if day:
            return _service("web", "Web search", OK, "A real search worked (last confirmed %s)." % day)
        return _service("web", "Web search", UNTESTED,
                        "Set up. Not tested here, so that nothing is sent. It turns Working after your first real search.")

    def _voice(self):
        status = self.server.voice.status()
        if status["input"] and status["output"]:
            return _service("voice", "Voice", OK, "Speaking and listening are available.")
        if status["output"]:
            return _service("voice", "Voice", UNSET, "NOVA can speak. Voice input is not set up.",
                            "Open Setup & updates › Voice input.")
        return _service("voice", "Voice", DOWN, "Speech is not available on this computer.")

    def _security(self):
        if not self.server.auth.configured():
            return _service("security", "Passcode lock", UNSET, "NOVA is open to anyone at this computer.",
                            "Set one in Setup & updates.")
        return _service("security", "Passcode lock", OK, "On. Locks after 8 hours without use.")

    def services(self, model):
        checks = [
            ("model", "Local AI model", lambda: self._model_service(model)),
            ("tasks", "Tasks", self._tasks),
            ("reminders", "Reminders", self._reminders),
            ("automations", "Automations", self._automations),
            ("mcp", "MCP tools", self._mcp),
            ("email", "Email", lambda: self._connected("email", "Email", self.server.mail.connector)),
            ("calendar", "Calendar", lambda: self._connected("calendar", "Calendar",
                                                             self.server.calendar.connector)),
            ("inbox", "Smart Inbox", self._inbox),
            ("whatsapp", "WhatsApp", self._whatsapp),
            ("web", "Web search", self._web),
            ("voice", "Voice", self._voice),
            ("security", "Passcode lock", self._security),
            ("remote", "Remote access", self._remote),
            ("backup", "Backup", self._backup),
        ]
        if not self.server.customer:  # the AI Brain is not part of the customer edition
            checks.insert(4, ("brain", "AI Brain", self._brain))
        found = []
        for identifier, name, check in checks:
            try:
                found.append(check())
            except Exception:  # one broken part must not hide the rest
                found.append(_service(identifier, name, DOWN, "Its saved data could not be read.",
                                      "Restart NOVA. If it stays, restore that file from a backup."))
        return found

    # --- history and warnings ----------------------------------------------------
    def history(self):
        try:
            runs = self.server.studio.overview()["runs"]
        except Exception:
            runs = []
        count = lambda status: sum(r["status"] == status for r in runs)
        return {"runs": [{k: r.get(k, "") for k in ("name", "time", "status", "reason", "ms", "error")}
                         for r in runs],
                "done": count("done"), "failed": count("failed"), "missed": count("missed"),
                "interrupted": count("interrupted")}

    def warnings(self, resources, model, services, history):
        limits = self.thresholds()
        found = []

        def warn(code, level, title, advice):
            found.append({"code": code, "level": level, "title": title, "advice": advice})

        free = resources["disk"]["free_bytes"]
        if free is not None and free < limits["disk_free_gb"] * GB:
            warn("disk", "critical" if free < 5 * GB else "warning",
                 "Disk space is low: %.1f GB free." % (free / GB),
                 "Empty the Bin and move large files. Unused models can be removed with: ollama rm <name>")
        pressure = resources["memory"]["pressure"]
        if pressure in ("warning", "critical"):
            warn("memory", pressure, "Memory pressure is %s." % ("high" if pressure == "critical" else "raised"),
                 "Close apps or browser tabs you aren't using. Use the 4B model rather than 9B.")
        swap = resources["swap"]["used_bytes"]
        if swap is not None and swap > limits["swap_gb"] * GB:
            warn("swap", "warning", "%.1f GB of swap is in use." % (swap / GB),
                 "The computer is short of memory. Close other apps; restarting it also clears swap.")
        cpu = resources["cpu_percent"]
        if cpu is not None and cpu > limits["cpu_percent"]:
            warn("cpu", "warning", "The processor is %d%% busy." % cpu,
                 "Normal while the model is answering. If it stays, check Activity Monitor.")
        median = model["latency"]["median_seconds"]
        if median is not None and median > limits["reply_seconds"]:
            warn("slow", "warning", "Replies are slow: typically %.0f seconds." % median,
                 "Close other apps, keep the 4B model, and plug in the power adaptor.")
        if model["latency"]["failures"] and not model["latency"]["replies"]:
            warn("replies", "warning", "Recent requests to the model failed.", "Press Test model.")
        size = self.monitor.device()["memory_bytes"]
        if "9b" in model["selected"] and size and size < 24 * GB:
            warn("large_model", "warning", "The 9B model is large for this computer.",
                 "Start NOVA without NOVA_MODEL to use the 4B model.")
        for s in services:
            if s["state"] in (DOWN, DEGRADED):
                warn("service_" + s["id"], "critical" if s["state"] == DOWN else "warning",
                     "%s: %s" % (s["name"], s["summary"]), s["advice"])
        if history["missed"]:
            warn("missed", "warning", "%s missed." % _plural(history["missed"], "scheduled run"),
                 "NOVA or the computer was off. Open Automations to run one now if you need it.")
        return sorted(found, key=lambda w: w["level"] != "critical")

    def installation(self):
        """Which computer this is and what it is in charge of. Names stay on screen only."""
        device = self.server.installation
        scheduling, why = device.scheduling()
        remote = self.server.remote.status()
        try:
            info = device.info()
        except Exception:
            info = {"name": "Unknown", "id": "", "mode": "unknown"}
        return {"name": info["name"], "id": info["id"][:8], "mode": info["mode"],
                "scheduling": scheduling, "why": why,
                "remote": remote["enabled"], "listening": bool(remote["listening"]),
                "paired": len(remote["devices"]),
                "signed_in": sum(d["signed_in"] for d in remote["devices"])}

    # --- what the screen asks for ---------------------------------------------
    def snapshot(self, fresh=False):
        with self.lock:
            when, cached = self._cached
            if cached and not fresh and self.clock() - when < CACHE_SECONDS:
                return cached
            resources, model = self.resources(), self.model()
            services = self.services(model)
            history = self.history()
            warnings = self.warnings(resources, model, services, history)
            overall = (DOWN if any(w["level"] == "critical" for w in warnings)
                       else DEGRADED if warnings else OK)
            result = {
                "generated": now_sg().strftime("%Y-%m-%d %H:%M:%S"), "overall": overall,
                "device": self.monitor.device(),
                "nova": {"version": self.server.build, "uptime_seconds": int(self.clock() - self.started),
                         "memory_bytes": resources["nova_bytes"]},
                "installation": self.installation(),
                "resources": resources, "model": model, "services": services, "automations": history,
                "warnings": warnings, "thresholds": self.thresholds(),
                "threshold_labels": {k: v[3] for k, v in THRESHOLDS.items()},
            }
            self._cached = (self.clock(), result)
            return result

    def report(self):
        """The sanitised report, as text. Only what is listed here ever goes in."""
        s = self.snapshot(fresh=True)
        device, resources, model = s["device"], s["resources"], s["model"]
        gb = lambda n: ("unknown" if n is None else "%.1f GB" % (n / GB) if n >= GB
                        else "%d MB" % (n // (1024 * 1024)))
        number = lambda n, unit="": "unknown" if n is None else "%s%s" % (n, unit)
        installed = {m["name"] for m in model["installed"]}
        names = {w["id"]: w["name"] for w in s["services"]}
        lines = [
            "NOVA diagnostic report",
            "Made %s (Singapore time)" % s["generated"],
            "Contains no names, file paths, messages, documents or passwords.",
            "",
            "NOVA version %s, running for %d minutes" % (s["nova"]["version"], s["nova"]["uptime_seconds"] // 60),
            "Overall: %s" % LABELS[s["overall"]],
            "Mode: %s; scheduled work here: %s; paired devices: %d" % (
                s["installation"]["mode"], "yes" if s["installation"]["scheduling"] else "no",
                s["installation"]["paired"]),
            "",
            "Computer",
            "  %s %s, %s, %s" % (device["system"], device["release"], device["machine"],
                                device["model"] or "model unknown"),
            "  %s processors, %s memory, Python %s" % (device["cores"], gb(device["memory_bytes"]),
                                                      device["python"]),
            "  Processor in use: %s" % number(resources["cpu_percent"], "%"),
            "  Memory in use: %s, pressure %s" % (gb(resources["memory"]["used_bytes"]),
                                                 resources["memory"]["pressure"] or "unknown"),
            "  Swap in use: %s" % gb(resources["swap"]["used_bytes"]),
            "  Disk: %s free of %s" % (gb(resources["disk"]["free_bytes"]), gb(resources["disk"]["total_bytes"])),
            "  NOVA memory: %s; model server memory: %s" % (gb(resources["nova_bytes"]),
                                                           gb(resources["model_bytes"])),
            "",
            "Model",
            "  Selected: %s" % (model["selected"] if model["selected"] in ("qwen3.5:4b", "qwen3.5:9b")
                                else "a custom model"),
            "  Ready: %s" % ("yes" if model["ready"] else "no"),
            "  Installed: 4B %s, 9B %s" % tuple("yes" if "qwen3.5:" + n in installed else "no"
                                                for n in ("4b", "9b")),
            "  Recent replies: %d ok, %d failed; typical time %s; speed %s" % (
                model["latency"]["replies"], model["latency"]["failures"],
                number(model["latency"]["median_seconds"], " s"),
                number(model["latency"]["tokens_per_second"], " tokens/s")),
            "",
            "Services",
        ]
        lines += ["  %s: %s" % (names[w["id"]], w["label"]) for w in s["services"]]
        h = s["automations"]
        lines += ["", "Recent automation runs: %d done, %d failed, %d missed, %d interrupted"
                  % (h["done"], h["failed"], h["missed"], h["interrupted"]),
                  "", "Warnings: %s" % (", ".join("%s (%s)" % (w["code"], w["level"]) for w in s["warnings"])
                                        or "none"),
                  "Warning limits: %s" % ", ".join("%s=%d" % i for i in sorted(s["thresholds"].items()))]
        return "\n".join(lines) + "\n"
