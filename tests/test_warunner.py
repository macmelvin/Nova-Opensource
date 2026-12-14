import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from nova import wabridge, warunner


class Child:
    number = 4000

    def __init__(self, command, **kwargs):
        Child.number += 1
        self.pid, self.command, self.kwargs, self.code = Child.number, command, kwargs, None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 0

    kill = terminate

    def wait(self, timeout=None):
        return self.code


class RunnerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "data").mkdir()
        program = root / "nova-whatsapp-bridge"
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
        self.registry = wabridge.Registry(root / "data")
        self.registry.save({"account_1": {"label": "Account 1", "port": 18081}})
        self.children, self.foreign, self.killed, self.notices = [], [], [], []
        self.runner = warunner.Runner(self.registry, program=program, popen=self.spawn,
                                      others=lambda folder: list(self.foreign), kill=self.kill,
                                      notify=lambda *a: self.notices.append(a))

    def spawn(self, command, **kwargs):
        self.children.append(Child(command, **kwargs))
        return self.children[-1]

    def kill(self, pid, sig):
        if pid in self.foreign:
            self.foreign.remove(pid)
            self.killed.append(pid)
            return
        raise OSError

    def status(self, state, detail=""):
        (self.registry.folder("account_1") / "nova-status.json").write_text(json.dumps({"state": state, "detail": detail}))

    def test_runs_in_its_own_folder_with_a_token_and_no_output(self):
        self.assertEqual(self.runner.start("account_1", number="6591234567"), "")
        child = self.children[0]
        self.assertEqual(child.kwargs["cwd"], str(self.registry.folder("account_1")))
        self.assertEqual(child.kwargs["stdout"], subprocess.DEVNULL)  # the bridge prints message text
        env = child.kwargs["env"]
        self.assertEqual(env["NOVA_BRIDGE_TOKEN"], self.runner.token("account_1"))
        self.assertNotEqual(env["NOVA_BRIDGE_PORT"], "8080")
        self.assertEqual(env["NOVA_PAIR_NUMBER"], "6591234567")
        self.assertNotIn("6591234567", self.registry.path.read_text())

    def test_somebody_elses_bridge_is_left_alone_unless_you_take_over(self):
        self.foreign = [777]
        self.assertEqual(self.runner.start("account_1"), "older")
        self.assertEqual((self.children, self.killed), ([], []))
        self.assertEqual(self.runner.state("account_1")["state"], "older")
        self.assertEqual(self.runner.start("account_1", replace=True), "")
        self.assertEqual(self.killed, [777])

    def test_reconnects_after_a_crash_but_not_after_you_disconnect(self):
        self.runner.start("account_1")
        self.children[-1].code = 1
        self.runner.tend(now=100)
        self.assertEqual(len(self.children), 2)
        self.children[-1].code = 1
        self.runner.tend(now=101)  # waits before trying again
        self.assertEqual(len(self.children), 2)
        self.runner.stop("account_1")
        self.runner.tend(now=10_000)
        self.assertEqual(len(self.children), 2)

    def test_expired_code_waits_for_you_and_unlinking_notifies_once(self):
        self.runner.start("account_1")
        self.status("expired")
        self.children[-1].code = 0
        self.runner.tend(now=100)
        self.assertEqual(len(self.children), 1)
        self.status("logged_out")
        self.runner.tend(now=200)
        self.runner.tend(now=300)
        self.assertEqual(len(self.notices), 1)

    def test_quitting_stops_bridges_and_starts_them_next_time(self):
        self.runner.start("account_1")
        self.runner.close()
        self.assertEqual(self.children[0].code, 0)
        self.assertTrue(self.registry.load()["account_1"]["run"])


if __name__ == "__main__":
    unittest.main()


from tests import test_integrations  # noqa: E402
from tests.test_integrations import PASS  # noqa: E402


class InWindowTest(unittest.TestCase):
    nova = test_integrations.BridgeTest.nova
    setUp = test_integrations.BridgeTest.setUp
    def test_voice_programs_install_with_homebrew_only(self):
        from nova import voice
        ran = []
        engine = voice.Voice(whisper="/nowhere/whisper-cli")
        class Done:
            returncode = 0
        engine.get_programs(run=lambda command, **kw: ran.append(command) or Done())
        for _ in range(100):
            if ran and not engine.programs["active"]:
                break
            __import__("time").sleep(0.02)
        self.assertEqual(ran[0][1:3], ["install", "whisper-cpp"])

    def test_passcode_changes_in_the_window_and_the_old_one_stops_working(self):
        nova = self.nova()
        new = "purple kettle harbour lamp"
        self.assertEqual(nova.call("/api/setup/changepasscode", {"current": "wrong wrong wrong", "passcode": new})[0], 403)
        self.assertEqual(nova.call("/api/setup/changepasscode", {"current": PASS, "passcode": new})[0], 200)
        with self.assertRaises(Exception):
            nova.server.auth.login(PASS)
        self.assertTrue(nova.server.auth.login(new))

    def test_connect_and_qr_need_an_added_account(self):
        nova = self.nova()
        self.assertEqual(nova.call("/api/wa/bridgeconnect", {"slot": "account_1"})[0], 400)
        self.assertEqual(nova.call("/api/wa/bridgeadd", {"slot": "account_1", "risk_ack": True, "passcode": PASS,
                                                        "confirm": "PAIR ACCOUNT 1"})[0], 200)  # NOVA picks the port
        nova.server.bridge.runner.program = Path("/nowhere")
        status, answer = nova.call("/api/wa/bridgeconnect", {"slot": "account_1"})
        self.assertEqual(status, 409)
        self.assertIn("no WhatsApp bridge", answer["error"])
