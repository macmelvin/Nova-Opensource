"""Installations, automation ownership and remote access. Temporary folders, loopback only."""
import http.client
import json
import socket
import ssl
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path

from nova import auth as a
from nova import device as d
from nova import gateway, remote, workflows
from nova.server import NovaServer
from nova.store import Store
from nova.when import now_sg

PASS = "correct horse battery"


class Qwen:
    def status(self):
        return {"ready": True, "detail": "x"}

    def models(self):
        return {"installed": [], "loaded": []}


def folder(case):
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return Path(tmp.name).resolve()


class DeviceTest(unittest.TestCase):
    def device(self, directory=None, mark="mac-a"):
        found = d.Device(directory or folder(self), mark=lambda: mark)
        self.addCleanup(found.close)
        return found

    def test_new_installations_are_unique_standalone_and_in_charge(self):
        one, two = self.device(), self.device()
        self.assertNotEqual(one.info()["id"], two.info()["id"])
        self.assertEqual((one.info()["mode"], one.may_schedule()), ("standalone", True))
        self.assertEqual(one.path.stat().st_mode & 0o777, 0o600)

    def test_a_copied_data_folder_gets_a_new_identity_and_runs_nothing(self):
        here = folder(self)
        original = self.device(here).info()
        copy = self.device(here, mark="mac-b")
        self.assertNotEqual(copy.info()["id"], original["id"])
        self.assertFalse(copy.may_schedule())

    def test_a_damaged_file_never_means_go_ahead(self):
        one = self.device()
        one.info()
        one.path.write_text("{")
        self.assertFalse(one.may_schedule())

    def test_only_one_process_per_data_folder_schedules(self):
        here = folder(self)
        first, second = self.device(here), self.device(here)
        self.assertTrue(first.may_schedule())
        self.assertFalse(second.may_schedule())
        first.close()
        self.assertTrue(second.may_schedule())

    def test_handover_stops_the_old_computer_first(self):
        old, new = self.device(), self.device(mark="mac-b")
        new.info()
        new._change(owner=False)
        code = old.release(new.info()["id"][:8])
        self.assertFalse(old.may_schedule())
        self.assertFalse(new.may_schedule())  # between the two, nobody runs
        new.claim(code)
        self.assertTrue(new.may_schedule())
        self.assertFalse(old.may_schedule())
        self.assertIsNotNone(new.owner_since())

    def test_handover_codes_are_checked(self):
        old, new, other = self.device(), self.device(), self.device()
        for x in (new, other):
            x._change(owner=False)
        code = old.release(new.info()["id"][:8])
        for wrong, who in ((code[:-1], new), ("NOVA-9-aaaa-bbbb", new), (code, other)):
            with self.assertRaises(d.DeviceError):
                who.claim(wrong)
        new.claim(code)
        back = new.release(old.info()["id"][:8])
        old.claim(back)
        with self.assertRaises(d.DeviceError):  # an old code can't take it again
            new.claim(code)
            new.claim(code)

    def test_clients_never_schedule(self):
        one = self.device()
        one.set_mode("client")
        self.assertFalse(one.may_schedule())
        with self.assertRaises(d.DeviceError):
            one.set_mode("server")

    def test_autostart_stores_no_secret(self):
        text = d.autostart_text("/Apps/a & b", "/data")
        self.assertIn("a &amp; b", text)
        self.assertIn("No passcode or key is stored", text)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = folder(self)
        self.auth = a.Auth(self.dir, iterations=1000)
        self.auth.set_passcode(PASS)
        self.server = NovaServer(("127.0.0.1", 0), Qwen(), Store(self.dir), auth=self.auth)
        self.addCleanup(self.server.server_close)
        self.remote = self.server.remote
        self.remote.filevault = lambda: "On"


class SchedulingTest(Base):
    def setUp(self):
        super().setUp()
        studio = self.studio = self.server.studio
        template = workflows.TEMPLATES["operations-report"]
        self.flow = studio.save(dict(template, sources=[s for s in template["sources"] if s["type"] == "tasks"]))
        studio.unlock(b"k" * 32)
        studio.turn_on(self.flow, studio.review(self.flow)["approval"])
        studio._change_state(self.flow, anchor=(now_sg() - timedelta(days=3)).isoformat())

    def test_the_computer_in_charge_runs_what_is_due_once(self):
        self.assertEqual(len(self.studio.tick()), 1)
        self.assertEqual(self.studio.tick(), [])

    def test_a_computer_not_in_charge_runs_nothing(self):
        self.server.installation.release("abcdef0123456789")
        self.assertEqual(self.studio.tick(), [])
        self.assertEqual(self.studio.overview()["runs"], [])
        state = next(s for s in self.server.health.snapshot(fresh=True)["services"]
                     if s["id"] == "automations")
        self.assertEqual(state["state"], "degraded")

    def test_what_was_due_before_taking_over_is_not_run_again(self):
        self.server.installation._change(
            owner_since=(now_sg() + timedelta(seconds=1)).replace(microsecond=0).isoformat())
        self.assertEqual(self.studio.tick(), [])
        self.assertEqual(self.studio.overview()["runs"], [])


class ActivationTest(Base):
    def test_off_by_default_and_nothing_listens(self):
        self.assertFalse(self.remote.settings()["enabled"])
        self.assertIsNone(gateway.start(self.server))
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_every_safety_check_must_pass(self):
        with self.assertRaisesRegex(remote.RemoteError, "host"):
            self.remote.enable(PASS, "127.0.0.1")
        self.server.installation.set_mode("host")
        self.remote.filevault = lambda: "Off"
        with self.assertRaisesRegex(remote.RemoteError, "FileVault"):
            self.remote.enable(PASS, "127.0.0.1")
        self.remote.filevault = lambda: "On"
        (self.dir / "loose.txt").write_text("x")
        (self.dir / "loose.txt").chmod(0o644)
        with self.assertRaisesRegex(remote.RemoteError, "readable only by you"):
            self.remote.enable(PASS, "127.0.0.1")
        self.assertFalse(self.remote.settings()["enabled"])

    def test_needs_the_passcode(self):
        self.server.installation.set_mode("host")
        with self.assertRaises(a.AuthError):
            self.remote.enable("not the passcode", "127.0.0.1")
        self.assertFalse(self.remote.settings()["enabled"])

    def test_public_and_catch_all_addresses_are_refused(self):
        for bad in ("0.0.0.0", "8.8.8.8", "224.0.0.1", "example.com", "::", ""):
            with self.assertRaises(remote.RemoteError, msg=bad):
                remote.private_address(bad)
        for good in ("192.168.1.20", "10.0.0.5", "100.100.1.2", "127.0.0.1"):
            self.assertEqual(remote.private_address(good), good)


class GatewayTest(Base):
    def setUp(self):
        super().setUp()
        self.server.installation.set_mode("host")
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()
        self.remote.enable(PASS, "127.0.0.1", self.port)
        self.gate = gateway.start(self.server)
        self.addCleanup(self.gate.server_close)
        self.addCleanup(self.gate.shutdown)
        self.trust = ssl.create_default_context(cafile=str(self.remote.cert))
        self.now = time.time()
        self.remote.clock = lambda: self.now

    def call(self, method, path, body=None, cookies=(), headers=None):
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.trust, timeout=20)
        sent = {"Content-Type": "application/json", "X-Nova-Build": self.server.build}
        if cookies:
            sent["Cookie"] = "; ".join(cookies)
        sent.update(headers or {})
        connection.request(method, path, None if body is None else json.dumps(body), sent)
        response = connection.getresponse()
        result = response.status, response.read().decode(), dict(response.getheaders())
        connection.close()
        return result

    def pair(self, name="Phone"):
        code = self.remote.new_pairing_code()
        status, _, headers = self.call("POST", "/api/remote/pair", {"code": code, "name": name})
        self.assertEqual(status, 200)
        return headers["Set-Cookie"]

    def signed_in(self, name="Phone"):
        device = self.pair(name).split(";")[0]
        status, _, headers = self.call("POST", "/api/auth/login", {"passcode": PASS}, [device])
        self.assertEqual(status, 200)
        return [device, headers["Set-Cookie"].split(";")[0]]

    def test_only_https_is_answered(self):
        plain = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        plain.sendall(b"GET /api/tasks HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        try:
            answer = plain.recv(500)
        except OSError:
            answer = b""
        plain.close()
        self.assertNotIn(b"HTTP/", answer)

    def test_the_certificate_cannot_vouch_for_other_sites(self):
        self.assertEqual(self.remote.key.stat().st_mode & 0o777, 0o600)
        text = ssl._ssl._test_decode_cert(str(self.remote.cert))
        self.assertEqual(text["subjectAltName"], (("IP Address", "127.0.0.1"),))
        self.assertEqual(len(self.remote.fingerprint().split(":")), 32)

    def test_a_stranger_sees_only_the_pairing_page(self):
        status, body, headers = self.call("GET", "/")
        self.assertIn("Pair this device", body)
        self.assertIn("Strict-Transport-Security", headers)
        for method, path in (("GET", "/api/tasks"), ("GET", "/api/status"), ("GET", "/app.js"),
                             ("GET", "/api/settings"), ("POST", "/api/auth/login"),
                             ("POST", "/api/chat"), ("DELETE", "/api/tasks/" + "0" * 32)):
            self.assertEqual(self.call(method, path, {} if method != "GET" else None)[0], 401, path)

    def test_pairing_codes_are_single_use_limited_and_expire(self):
        code = self.remote.new_pairing_code()
        self.assertEqual(self.call("POST", "/api/remote/pair", {"code": code, "name": "a"})[0], 200)
        self.assertEqual(self.call("POST", "/api/remote/pair", {"code": code, "name": "b"})[0], 403)
        code = self.remote.new_pairing_code()
        for _ in range(remote.PAIR_TRIES):
            self.assertEqual(self.call("POST", "/api/remote/pair", {"code": "AAAAA-AAAAA"})[0], 403)
        self.assertEqual(self.call("POST", "/api/remote/pair", {"code": code})[0], 403)
        code = self.remote.new_pairing_code()
        self.now += remote.PAIR_SECONDS + 1
        self.assertEqual(self.call("POST", "/api/remote/pair", {"code": code})[0], 403)
        self.assertNotIn(code.replace("-", ""), self.remote.path.read_text())

    def test_pairing_alone_is_not_enough(self):
        cookie = self.pair()
        for flag in ("HttpOnly", "Secure", "SameSite=Strict"):
            self.assertIn(flag, cookie)
        device = cookie.split(";")[0]
        self.assertEqual(self.call("GET", "/api/tasks", cookies=[device])[0], 401)
        self.assertEqual(self.call("POST", "/api/auth/login", {"passcode": "wrong one"}, [device])[0], 401)
        status, _, headers = self.call("POST", "/api/auth/login", {"passcode": PASS}, [device])
        self.assertIn("Secure", headers["Set-Cookie"])

    def test_everyday_use_works(self):
        cookies = self.signed_in()
        self.assertEqual(self.call("GET", "/", cookies=cookies)[0], 200)
        self.assertEqual(self.call("GET", "/app.js", cookies=cookies)[0], 200)
        status, body, _ = self.call("POST", "/api/tasks", {"title": "From my phone"}, cookies)
        self.assertEqual(status, 201, body)
        self.assertIn("From my phone", self.call("GET", "/api/tasks", cookies=cookies)[1])
        self.assertEqual(self.call("GET", "/api/health", cookies=cookies)[0], 200)
        self.assertIs(json.loads(self.call("GET", "/api/settings", cookies=cookies)[1])["on_this_computer"],
                      False)

    def test_setup_and_outward_actions_stay_on_the_computer(self):
        cookies = self.signed_in()
        for method, path in (
                ("POST", "/api/brain/folders"), ("POST", "/api/brain/choose"), ("POST", "/api/mcp/enable"),
                ("POST", "/api/auto/run"), ("POST", "/api/auto/on"), ("POST", "/api/auto/save"),
                ("POST", "/api/mail/send"), ("POST", "/api/mail/approve"), ("POST", "/api/cal/apply"),
                ("POST", "/api/notes/save"), ("POST", "/api/wa/send"),
                ("GET", "/api/wa"), ("POST", "/api/voice/speak"), ("POST", "/api/remote/revoke"),
                ("POST", "/api/remote/disable"), ("POST", "/api/health/thresholds"),
                ("POST", "/api/health/model"), ("DELETE", "/api/brain/1")):
            status = self.call(method, path, {} if method != "GET" else None, cookies)[0]
            self.assertEqual(status, 403, path)

    def test_chat_cannot_be_used_to_search_the_web(self):
        cookies = self.signed_in()
        status = self.call("POST", "/api/chat", {"message": "hi", "web_query": "x",
                                                 "conversation_id": "0" * 32}, cookies)[0]
        self.assertEqual(status, 403)

    def test_the_chat_box_works_but_never_searches_the_web(self):
        cookies = self.signed_in()
        status, body, _ = self.call("POST", "/api/web/prepare",
                                    {"message": "search the web for news", "toggle": False}, cookies)
        self.assertEqual((status, json.loads(body)), (200, {"web": False}))
        self.assertEqual(self.call("POST", "/api/web/prepare",
                                   {"message": "news", "toggle": True}, cookies)[0], 403)

    def test_a_session_works_only_on_the_device_that_made_it(self):
        first, second = self.signed_in("one"), self.signed_in("two")
        self.assertEqual(self.call("GET", "/api/tasks", cookies=[first[1]])[0], 401)
        self.assertEqual(self.call("GET", "/api/tasks", cookies=[second[0], first[1]])[0], 401)
        local = self.auth.login(PASS)  # a sign-in made on the computer itself
        stolen = "nova_session_%d=%s" % (self.port, local)
        self.assertEqual(self.call("GET", "/api/tasks", cookies=[first[0], stolen])[0], 401)

    def test_removing_a_device_shuts_it_out_at_once(self):
        first, second = self.signed_in("one"), self.signed_in("two")
        token = first[1].split("=")[1]
        self.remote.revoke(first[0].split("=")[1].split(".")[0])
        self.assertEqual(self.call("GET", "/api/tasks", cookies=first)[0], 401)
        self.assertIsNone(self.auth.key(token, False))
        self.assertEqual(self.call("GET", "/api/tasks", cookies=second)[0], 200)
        self.remote.revoke("all")
        self.assertEqual(self.call("GET", "/api/tasks", cookies=second)[0], 401)

    def test_turning_it_off_closes_the_door(self):
        cookies = self.signed_in()
        self.remote.disable()
        self.assertEqual(self.call("GET", "/api/tasks", cookies=cookies)[0], 403)
        self.assertEqual(self.call("GET", "/")[0], 403)

    def test_remote_sign_in_ends_after_an_idle_hour_despite_background_checks(self):
        cookies = self.signed_in()
        for _ in range(3):
            self.now += remote.IDLE_SECONDS // 3 - 1
            self.assertEqual(self.call("GET", "/api/health", cookies=cookies)[0], 200)
        self.now += 60
        self.assertEqual(self.call("GET", "/api/health", cookies=cookies)[0], 401)

    def test_other_websites_and_wrong_names_are_refused(self):
        cookies = self.signed_in()
        for headers in ({"Origin": "https://evil.example"}, {"Host": "evil.example"},
                        {"Origin": "http://127.0.0.1:%d" % self.port}):
            self.assertEqual(self.call("GET", "/api/tasks", cookies=cookies, headers=headers)[0], 403)

    def test_settings_from_another_computer_count_for_nothing(self):
        self.server.installation.mark = lambda: "another computer"
        self.assertFalse(self.remote.active())

    def test_the_report_names_no_device_or_address(self):
        self.signed_in("Marigold-Phone")
        report = self.server.health.report()
        self.assertIn("Remote access: Operational", report)
        for private in ("Marigold", "127.0.0.1", self.server.installation.info()["id"][:8]):
            self.assertNotIn(private, report)


if __name__ == "__main__":
    unittest.main()
