"""NOVA-032: guided account setup and voice-model download, with made-up data only."""
import hashlib
import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from nova import auth as a, calendars, connections, mail, voice
from nova.engine import Engine
from nova.server import NovaServer
from nova.store import Store

PASS = "correct horse battery"


class FakeImap:
    """Stands in for a mail server: accepts one app password."""
    logins = []

    def __init__(self, host, port, **kw):
        pass

    def login(self, user, password):
        FakeImap.logins.append(user)
        if password != "good-app-password":
            raise mail.imaplib.IMAP4.error("nope")

    def select(self, name, readonly=False):
        return "OK", [b"0"]

    def logout(self):
        pass


class Nova:
    def __init__(self, case, customer=False):
        self.dir = Path(tempfile.mkdtemp())
        case.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.server = NovaServer(("127.0.0.1", 0), Engine(), Store(self.dir / "data"),
                                 auth=a.Auth(self.dir / "data", iterations=1000))
        self.server.customer = customer
        self.server.accounts.imap = FakeImap
        self.server.accounts.calendar = lambda writable=False: calendars.AppleCalendar(
            writable=writable, run=lambda request: {"events": []})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        case.addCleanup(self.server.server_close)
        case.addCleanup(self.server.shutdown)
        self.case, self.cookie = case, ""

    def call(self, path, body=None, method="POST"):
        link = HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        self.case.addCleanup(link.close)
        link.request(method, path, None if method == "GET" else json.dumps(body or {}),
                     {"Content-Type": "application/json", "Cookie": self.cookie})
        reply = link.getresponse()
        data = json.loads(reply.read() or b"{}")
        if reply.getheader("Set-Cookie"):
            self.cookie = reply.getheader("Set-Cookie").split(";")[0]
        return reply.status, data


class AccountsTest(unittest.TestCase):
    def setUp(self):
        for target, value in (("nova.server.filevault_status", "On"),):
            patch = mock.patch(target, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.stored = {}
        for name, fake in (("store_password", lambda address, password: self.stored.__setitem__(address, password)),
                           ("read_password", lambda address: self.stored[address]),
                           ("delete_password", lambda address: self.stored.pop(address, None))):
            patch = mock.patch.object(connections, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def nova(self, customer=False):
        nova = Nova(self, customer)
        self.assertEqual(nova.call("/api/setup/passcode", {"passcode": PASS})[0], 200)
        return nova

    def add(self, nova, **over):
        body = dict(address="demo@gmail.example".replace(".example", ".com"), password="good-app-password",
                    passcode=PASS)
        return nova.call("/api/accounts/email", dict(body, **over))

    def test_connect_email_from_the_window_starts_read_only(self):
        nova = self.nova()
        code, data = self.add(nova)
        self.assertEqual(code, 200, data)
        self.assertEqual(data["mail"], [{"address": "demo@gmail.com", "can_send": False}])
        self.assertEqual(self.stored["demo@gmail.com"], "good-app-password")
        self.assertFalse(nova.server.mail.connector.synthetic)  # used at once, no restart
        saved = (nova.dir / "data" / "connections.json").read_text()
        self.assertNotIn("good-app-password", saved)
        self.assertNotIn("good-app-password", json.dumps(nova.call("/api/accounts/status")[1]))

    def test_every_change_needs_the_passcode_again(self):
        nova = self.nova()
        for over in ({"passcode": "wrong wrong wrong"}, {"passcode": ""}):
            self.assertEqual(self.add(nova, **over)[0], 403)
        self.assertEqual(nova.call("/api/accounts/calendar", {})[0], 403)
        self.assertEqual(self.stored, {})
        self.assertEqual(nova.call("/api/accounts/status")[1]["mail"], [])

    def test_wrong_app_password_and_outlook_are_refused_clearly(self):
        nova = self.nova()
        code, data = self.add(nova, password="bad")
        self.assertEqual(code, 502)
        self.assertIn("app password", data["error"])
        self.assertEqual(self.stored, {})
        code, data = self.add(nova, address="me@outlook.com")
        self.assertEqual(code, 400)
        self.assertIn("Microsoft", data["error"])

    def test_sending_needs_its_own_approval_and_read_only_undoes_it(self):
        nova = self.nova()
        self.add(nova)
        ask = {"address": "demo@gmail.com", "passcode": PASS}
        self.assertEqual(nova.call("/api/accounts/allowsending", ask)[0], 400)  # box not ticked
        self.assertEqual(nova.call("/api/accounts/allowsending", dict(ask, approved=True))[1]["mail"][0]["can_send"], True)
        self.assertTrue(nova.server.mail.connector.accounts()[0]["can_send"])
        self.assertFalse(nova.call("/api/accounts/readonly", {})[1]["mail"][0]["can_send"])
        self.assertFalse(nova.server.mail.connector.accounts()[0]["can_send"])

    def test_calendar_connects_read_only_then_changes_need_approval(self):
        nova = self.nova()
        data = nova.call("/api/accounts/calendar", {"passcode": PASS})[1]
        self.assertEqual(data["calendar"], {"can_change": False})
        self.assertFalse(nova.server.calendar.connector.writable)
        self.assertEqual(nova.call("/api/accounts/allowchanges", {"passcode": PASS})[0], 400)
        nova.call("/api/accounts/allowchanges", {"passcode": PASS, "approved": True})
        self.assertTrue(nova.server.calendar.connector.writable)

    def test_calendar_permission_refusal_shows_the_reason(self):
        nova = self.nova()
        def refuse(request):
            raise calendars.CalendarError("macOS has not allowed calendar access.", 403)
        nova.server.accounts.calendar = lambda writable=False: calendars.AppleCalendar(run=refuse)
        code, data = nova.call("/api/accounts/calendar", {"passcode": PASS})
        self.assertEqual((code, data["error"]), (403, "macOS has not allowed calendar access."))
        self.assertIsNone(nova.call("/api/accounts/status")[1]["calendar"])

    def test_no_real_account_without_filevault_and_removal_deletes_the_password(self):
        nova = self.nova()
        with mock.patch("nova.server.filevault_status", return_value="Off"):
            code, data = self.add(nova)
        self.assertEqual(code, 403)
        self.assertIn("FileVault", data["error"])
        self.add(nova)
        nova.call("/api/accounts/remove", {"target": "demo@gmail.com"})
        self.assertEqual(self.stored, {})
        self.assertTrue(nova.server.mail.connector.synthetic)

    def test_works_the_same_in_the_customer_edition(self):
        nova = self.nova(customer=True)
        self.assertEqual(self.add(nova)[0], 200)

    def test_nothing_without_signing_in(self):
        nova = self.nova()
        nova.cookie = ""
        self.assertEqual(nova.call("/api/accounts/status")[0], 401)
        self.assertEqual(self.add(nova)[0], 401)


class Files(BaseHTTPRequestHandler):
    body = b"made-up speech model"

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


class VoiceSetupTest(unittest.TestCase):
    def serve(self):
        web = HTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        return "http://127.0.0.1:%d/model" % web.server_address[1]

    def wait(self, v):
        for _ in range(100):
            if not v.download["active"]:
                return
            time.sleep(0.05)

    def test_status_says_exactly_what_is_missing(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        v = voice.Voice(whisper="/bin/echo", model=folder / "m.bin")
        with mock.patch("nova.config.INSTALLED", True):
            status = v.status()
        self.assertEqual((status["program"], status["model"], status["input"]), (True, False, False))
        self.assertIn("Setup & updates", status["detail"])
        self.assertNotIn("setup_voice.sh", status["detail"])
        with mock.patch("nova.platforms.is_mac", return_value=True):
            gone = voice.Voice(whisper=str(folder / "nope"), model=folder / "m.bin")
            (folder / "m.bin").write_bytes(b"x")
            self.assertIn("brew install whisper.cpp", gone.status()["detail"])

    def test_model_downloads_checks_its_fingerprint_and_is_put_in_place(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        v = voice.Voice(whisper="/bin/echo", model=folder / "models" / "m.bin")
        v.get_model(self.serve(), hashlib.sha256(Files.body).hexdigest(), len(Files.body))
        self.wait(v)
        self.assertEqual(v.download["error"], "")
        self.assertEqual((folder / "models" / "m.bin").read_bytes(), Files.body)
        self.assertTrue(v.status()["input"])
        with self.assertRaises(voice.VoiceError):
            v.get_model()  # already there

    def test_a_damaged_download_is_thrown_away(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        v = voice.Voice(whisper="/bin/echo", model=folder / "m.bin")
        v.get_model(self.serve(), "0" * 64, 10)
        self.wait(v)
        self.assertIn("damaged", v.download["error"])
        self.assertEqual(list(folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
