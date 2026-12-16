"""System Health: states, warnings, the sanitised report and the session lock. Made-up data."""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from nova import auth as a
from nova import health, sysmon, workflows
from nova.engine import EngineError, OllamaEngine
from nova.server import NovaServer
from nova.store import Store

PASS = "correct horse battery"
GB = 1024 ** 3


class Computer(sysmon.Monitor):
    """A computer whose readings the test chooses."""

    def __init__(self):
        self.cpu, self.pressure, self.swapped, self.free = 10, "normal", 0, 200 * GB

    def device(self):
        return {"system": "TestOS", "release": "1", "machine": "arm64", "model": "Test1",
                "cores": 8, "memory_bytes": 16 * GB, "python": "3.9"}

    def cpu_percent(self):
        return self.cpu

    def memory(self):
        return {"used_bytes": 8 * GB, "pressure": self.pressure}

    def swap(self):
        return {"used_bytes": self.swapped, "total_bytes": 8 * GB}

    def disk(self, path):
        return {"total_bytes": 500 * GB, "free_bytes": self.free}

    def processes(self):
        return {"nova_bytes": 25 * 1024 * 1024, "model_bytes": 4 * GB}


class Qwen:
    def __init__(self):
        self.ready, self.reachable, self.recent, self.calls = True, True, [], 0

    def status(self):
        return {"ready": self.ready, "detail": "x"}

    def models(self):
        if not self.reachable:
            return None
        return {"installed": [{"name": "qwen3.5:4b", "bytes": 3 * GB}], "loaded": []}

    def complete_json(self, messages, schema):
        self.calls += 1
        return '{"ok": true}'


class Base(unittest.TestCase):
    passcode = True

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.auth = a.Auth(self.dir, iterations=1000)
        if self.passcode:
            self.auth.set_passcode(PASS)
        self.qwen = Qwen()
        self.server = NovaServer(("127.0.0.1", 0), self.qwen, Store(self.dir), auth=self.auth)
        self.addCleanup(self.server.server_close)
        self.computer = Computer()
        self.health = self.server.health = health.Health(self.server, monitor=self.computer)
        self.server.tasks.last_check, self.server.tasks.check_failed = time.time(), ""
        self.server.studio.last_tick = time.time()

    def look(self):
        return self.health.snapshot(fresh=True)

    def state(self, identifier):
        return next(s for s in self.look()["services"] if s["id"] == identifier)["state"]

    def codes(self):
        return {w["code"] for w in self.look()["warnings"]}


class StateTest(Base):
    def test_the_five_kinds_of_state_are_told_apart(self):
        self.assertEqual(self.state("model"), "operational")
        self.assertEqual(self.state("email"), "demo")
        self.assertEqual(self.state("whatsapp"), "demo")
        self.assertEqual(self.state("automations"), "unconfigured")
        self.assertEqual(self.state("brain"), "unconfigured")
        self.qwen.ready = self.qwen.reachable = False
        self.assertEqual(self.state("model"), "unavailable")
        self.server.tasks.check_failed = "OSError"
        self.assertEqual(self.state("reminders"), "degraded")

    def test_a_healthy_set_up_has_no_warnings(self):
        result = self.look()
        self.assertEqual((result["overall"], result["warnings"]), ("operational", []))

    def test_stalled_or_stopped_reminders(self):
        self.server.tasks.last_check = time.time() - 600
        self.assertEqual(self.state("reminders"), "degraded")
        del self.server.tasks.last_check
        self.assertEqual(self.state("reminders"), "unavailable")

    def test_automation_trouble_and_history(self):
        flow = self.server.studio.from_template("operations-report")
        self.assertEqual(self.state("automations"), "operational")
        self.server.studio._change_state(flow, problem="Turned off after 3 failures: x")
        self.assertEqual(self.state("automations"), "degraded")
        self.server.studio._change_state(flow, problem="")
        for n, status in enumerate(("done", "failed", "missed")):
            self.server.studio._log({"id": "r%d" % n, "workflow": flow, "reason": "schedule",
                                     "time": "2026-12-11 09:0%d" % n, "status": status,
                                     "ms": 1, "items": 0, "new": 0, "error": ""})
        history = self.look()["automations"]
        self.assertEqual((history["done"], history["failed"], history["missed"]), (1, 1, 1))
        self.assertIn("missed", self.codes())

    def test_missing_brain_folder_is_degraded(self):
        folder = self.dir.parent / (self.dir.name + "-docs")
        folder.mkdir()
        (folder / "a.md").write_text("hello")
        self.server.workspaces.add_folder("business", str(folder))
        self.assertEqual(self.state("brain"), "operational")
        (folder / "a.md").unlink()
        folder.rmdir()
        self.assertEqual(self.state("brain"), "degraded")

    def test_mcp_is_hidden_from_health(self):
        self.server.hub.enable("demo", True)
        self.assertNotIn("mcp", [s["id"] for s in self.look()["services"]])

    def test_a_damaged_file_marks_one_service_only(self):
        self.server.studio.directory.mkdir(parents=True, exist_ok=True)
        (self.server.studio.directory / "workflows.json").write_text("{broken")
        self.assertEqual(self.state("automations"), "unavailable")
        self.assertEqual(self.state("tasks"), "operational")

    def test_real_connections_are_not_claimed_to_work_until_tested(self):
        calls = []
        connector = self.server.calendar.connector
        connector.synthetic = False
        original = connector.events
        connector.events = lambda *x: calls.append(1) or original(*x)
        self.assertEqual(self.state("calendar"), "untested")
        self.assertEqual(calls, [])  # looking at health reads nothing
        self.health.test_connections()
        self.assertEqual(self.state("calendar"), "operational")
        connector.events = lambda *x: 1 / 0
        self.health.test_connections()
        self.assertEqual(self.state("calendar"), "unavailable")

    def test_looking_never_runs_the_model(self):
        for _ in range(3):
            self.look()
        self.assertEqual(self.qwen.calls, 0)


class WarningTest(Base):
    def test_resource_warnings_and_advice(self):
        self.computer.free, self.computer.pressure = 3 * GB, "critical"
        self.computer.swapped, self.computer.cpu = 6 * GB, 97
        self.qwen.recent = [{"ok": True, "seconds": 90, "tokens_per_second": 2}]
        found = self.look()
        self.assertEqual({w["code"] for w in found["warnings"]}, {"disk", "memory", "swap", "cpu", "slow"})
        self.assertTrue(all(w["advice"] for w in found["warnings"]))
        self.assertEqual(found["overall"], "unavailable")

    def test_limits_are_configurable_saved_and_checked(self):
        self.computer.swapped = 6 * GB
        self.assertIn("swap", self.codes())
        self.health.set_thresholds({"swap_gb": 8})
        self.assertNotIn("swap", self.codes())
        self.assertEqual(health.Health(self.server, monitor=self.computer).thresholds()["swap_gb"], 8)
        for bad in ({"swap_gb": 0}, {"swap_gb": "8"}, {"swap_gb": True}, {"other": 1}, {}, None):
            with self.assertRaises(health.HealthError):
                self.health.set_thresholds(bad)
        self.health.path.write_text("[]")
        self.assertEqual(self.health.thresholds()["swap_gb"], 4)

    def test_unknown_readings_raise_no_false_alarm(self):
        self.health.monitor = type("Blind", (sysmon.Monitor,), {
            "disk": lambda s, p: {"total_bytes": None, "free_bytes": None}})()
        self.assertEqual(self.codes(), set())


class ReportTest(Base):
    def test_nothing_private_gets_into_the_report(self):
        secrets_ = ["Zebra-Client", "marigold-payroll", "hunter2secret", "alex@client.example",
                    "Quotation", str(self.dir), PASS]
        self.server.workspaces.add_client("Zebra-Client")
        self.server.tasks.create({"title": "marigold-payroll"})
        config = dict(workflows.TEMPLATES["operations-report"], name="marigold-payroll")
        flow = self.server.studio.save(config)
        self.server.studio._log({"id": "r", "workflow": flow, "reason": "manual", "time": "2026-12-11 09:00",
                                 "status": "failed", "ms": 1, "items": 0, "new": 0,
                                 "error": "login hunter2secret failed for alex@client.example"})
        self.qwen.status = lambda: {"ready": False, "detail": "hunter2secret " + str(self.dir)}
        text = self.health.report()
        self.assertIn("1 failed", text)
        for secret in secrets_:
            self.assertNotIn(secret, text)
        self.assertNotRegex(text, r"/Users/|/private/|@")

    def test_a_custom_model_name_is_not_copied(self):
        original = health.config.MODEL
        health.config.MODEL = "marigold-private-finetune"
        self.addCleanup(setattr, health.config, "MODEL", original)
        self.assertNotIn("marigold", self.health.report())


class TimingTest(unittest.TestCase):
    def test_engine_keeps_numbers_only(self):
        engine = OllamaEngine("http://127.0.0.1:1", "qwen3.5:4b", 100, 100)
        with self.assertRaises(EngineError):
            engine.complete_json([{"role": "user", "content": "secret words"}], {})
        with self.assertRaises(EngineError):
            list(engine.stream_chat([{"role": "user", "content": "secret words"}]))
        self.assertEqual(list(engine.recent), [{"ok": False}, {"ok": False}])
        engine._timed(time.time() - 2, None, {"eval_count": 50, "eval_duration": 1e9})
        self.assertEqual(engine.recent[-1]["tokens_per_second"], 50.0)
        self.assertNotIn("secret", json.dumps(list(engine.recent)))
        self.assertIsNone(engine.models())


class MacTest(unittest.TestCase):
    def test_parses_macos_answers(self):
        answers = {
            "hw.memsize": "17179869184\n", "hw.model": "Mac15,12\n",
            "kern.memorystatus_vm_pressure_level": "2\n",
            "vm.swapusage": "total = 4096.00M  used = 1024.00M  free = 3072.00M  (encrypted)\n",
        }

        def run(*command):
            if command[0].endswith("sysctl"):
                return answers.get(command[-1], "")
            if command[0].endswith("vm_stat"):
                return ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                        "Pages active: 100.\nPages wired down: 50.\nPages occupied by compressor: 10.\n")
            if "pid=,rss=,comm=" in command:
                return " 1 100 /usr/local/bin/ollama\n 2 200 /x/ollama_llama_server\n 3 900 /bin/zsh\n"
            return "50.0\n30.0\n"

        mac = sysmon.MacMonitor(run=run)
        self.assertEqual(mac.device()["memory_bytes"], 16 * GB)
        self.assertEqual(mac.memory(), {"used_bytes": 160 * 16384, "pressure": "warning"})
        self.assertEqual(mac.swap()["used_bytes"], GB)
        self.assertEqual(mac.processes()["model_bytes"], 300 * 1024)

    def test_failed_commands_give_unknown(self):
        mac = sysmon.MacMonitor(run=lambda *c: "")
        self.assertEqual(mac.memory(), {"used_bytes": None, "pressure": None})
        self.assertEqual(mac.swap(), {"used_bytes": None, "total_bytes": None})
        self.assertIsNone(mac.cpu_percent())

    def test_other_systems_get_the_generic_monitor(self):
        plain = sysmon.Monitor()
        self.assertIsNone(plain.cpu_percent())
        self.assertTrue(plain.disk(".")["free_bytes"])


class ServerTest(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.cookie = ""
        self.cookie = self.call("/api/auth/login", {"passcode": PASS})[2].split(";")[0]

    def call(self, path, body=None, extra=None):
        headers = {"Content-Type": "application/json", "Cookie": self.cookie,
                   "X-Nova-Build": self.server.build}
        headers.update(extra or {})
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.server.server_address[1], path),
            None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status, r.read().decode(), r.headers.get("Set-Cookie", "")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode(), ""

    def test_locked_without_signing_in(self):
        self.cookie = ""
        for path, body in (("/api/health", None), ("/api/health/report", {}),
                           ("/api/health/model", {}), ("/api/health/thresholds", {})):
            self.assertEqual(self.call(path, body)[0], 401, path)

    def test_monitoring_never_extends_the_session(self):
        session = self.auth.sessions[self.cookie.split("=")[1]]
        long_ago = session[2] = time.time() - a.IDLE_SECONDS + 100
        self.assertEqual(self.call("/api/health")[0], 200)
        self.assertEqual(session[2], long_ago)
        session[2] = time.time() - a.IDLE_SECONDS - 1
        self.assertEqual(self.call("/api/health")[0], 401)

    def test_actions(self):
        self.assertEqual(self.call("/api/health/model", {})[0], 200)
        self.assertEqual(self.qwen.calls, 1)
        self.server.generating.acquire()
        self.assertEqual(self.call("/api/health/model", {})[0], 409)
        self.server.generating.release()
        self.assertEqual(self.call("/api/health/connections", {})[0], 200)
        self.assertEqual(self.call("/api/health/thresholds", {"thresholds": {"swap_gb": 99}})[0], 400)
        self.assertIn("NOVA diagnostic report", self.call("/api/health/report", {})[1])
        self.assertEqual(self.call("/api/health/restart", {})[0], 404)

    def test_another_website_cannot_use_it(self):
        self.assertEqual(self.call("/api/health/report", {}, {"Origin": "http://evil.example"})[0], 403)


if __name__ == "__main__":
    unittest.main()
