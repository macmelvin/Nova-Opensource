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

from nova import auth as a, calendars, cloudai, connections, gtasks, mail, voice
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


    def raw(self, path, method="GET", data=None, headers=None):
        link = HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        self.case.addCleanup(link.close)
        link.request(method, path, data, dict({"Cookie": self.cookie}, **(headers or {})))
        reply = link.getresponse()
        return reply.status, reply.read(), reply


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

    def nova(self, customer=False, accept=True):
        nova = Nova(self, customer)
        self.assertEqual(nova.call("/api/setup/passcode", {"passcode": PASS})[0], 200)
        if accept and not customer:  # the WhatsApp risk box is ticked once; tests that need it unticked pass accept=False
            self.assertEqual(nova.call("/api/wa/bridgeriskaccept", {"risk_ack": True, "passcode": PASS})[0], 200)
        return nova

    def add(self, nova, **over):
        body = dict(address="demo@gmail.example".replace(".example", ".com"), password="good-app-password",
                    passcode=PASS)
        return nova.call("/api/accounts/email", dict(body, **over))

    def test_connect_email_from_the_window_starts_read_only(self):
        nova = self.nova()
        code, data = self.add(nova)
        self.assertEqual(code, 200, data)
        self.assertEqual(data["mail"], [{"address": "demo@gmail.com", "can_send": False, "can_delete": False}])
        self.assertEqual(self.stored["demo@gmail.com"], "good-app-password")
        self.assertFalse(nova.server.mail.connector.synthetic)  # used at once, no restart
        saved = (nova.dir / "data" / "connections.json").read_text()
        self.assertNotIn("good-app-password", saved)
        self.assertNotIn("good-app-password", json.dumps(nova.call("/api/accounts/status")[1]))

    def test_the_password_is_in_no_file_status_or_report(self):
        nova = self.nova()
        self.add(nova)
        self.add(nova, password="bad-app-password-999")  # a refused one too
        everything = b"".join(p.read_bytes() for p in nova.dir.rglob("*") if p.is_file())
        reports = json.dumps([nova.call("/api/accounts/status")[1], nova.call("/api/health/report")[1],
                              nova.call("/api/settings", method="GET")[1]]).encode()
        for secret in (b"good-app-password", b"bad-app-password-999"):
            self.assertNotIn(secret, everything + reports)

    def test_a_gmail_refusal_explains_what_to_do(self):
        nova = self.nova()
        code, data = self.add(nova, password="wrong")
        self.assertEqual(code, 502)
        self.assertIn("16-letter app password", data["error"])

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
        self.assertEqual(code, 400)  # Microsoft takes no password from NOVA, so say what to do instead
        self.assertIn("Forward your Outlook mail to Gmail", data["error"])
        self.assertEqual(self.stored, {})

    def test_a_second_account_connects_and_can_be_removed(self):
        nova = self.nova()
        self.assertEqual(self.add(nova)[0], 200)
        self.assertEqual(self.add(nova, address="me@yahoo.com")[0], 200)
        mail = nova.call("/api/accounts/status")[1]["mail"]
        self.assertEqual(sorted(a["address"] for a in mail), ["demo@gmail.com", "me@yahoo.com"])
        self.assertTrue(all(a["can_send"] is False for a in mail))  # all start read-only
        self.assertEqual(nova.call("/api/accounts/remove", {"target": "me@yahoo.com", "passcode": PASS})[0], 200)

    def test_sending_needs_its_own_approval_and_read_only_undoes_it(self):
        nova = self.nova()
        self.add(nova)
        ask = {"address": "demo@gmail.com", "passcode": PASS}
        self.assertEqual(nova.call("/api/accounts/allowsending", ask)[0], 400)  # box not ticked
        self.assertEqual(nova.call("/api/accounts/allowsending", dict(ask, approved=True))[1]["mail"][0]["can_send"], True)
        self.assertTrue(nova.server.mail.connector.accounts()[0]["can_send"])
        self.assertFalse(nova.call("/api/accounts/readonly", {})[1]["mail"][0]["can_send"])
        self.assertFalse(nova.server.mail.connector.accounts()[0]["can_send"])

    def test_deleting_email_is_off_needs_passcode_and_approval_and_read_only_undoes_it(self):
        nova = self.nova()
        self.add(nova)
        ask = {"address": "demo@gmail.com", "passcode": PASS}
        self.assertEqual(nova.call("/api/accounts/status")[1]["mail"][0]["can_delete"], False)
        self.assertEqual(nova.call("/api/accounts/allowdelete", ask)[0], 400)  # box not ticked
        self.assertEqual(nova.call("/api/accounts/allowdelete", dict(ask, approved=True, passcode="wrong wrong wrong"))[0], 403)
        self.assertEqual(nova.call("/api/accounts/allowdelete", dict(ask, approved=True))[1]["mail"][0]["can_delete"], True)
        self.assertEqual(nova.call("/api/accounts/status")[1]["mail"][0]["can_send"], False)  # separate switch
        self.assertTrue(nova.server.mail.connector.accounts()[0]["can_delete"])
        self.assertFalse(nova.call("/api/accounts/readonly", {})[1]["mail"][0]["can_delete"])
        self.assertFalse(nova.server.mail.connector.accounts()[0]["can_delete"])

    def test_calendar_connects_read_only_then_changes_need_approval(self):
        nova = self.nova()
        data = nova.call("/api/accounts/calendar", {"passcode": PASS})[1]
        self.assertEqual(data["calendar"], {"source": "apple", "can_change": False})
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
            self.assertIn("Install voice programs", gone.status()["detail"])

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


# ---- NOVA-032: WhatsApp through a bridge. A made-up bridge database and a made-up send endpoint. ----
import sqlite3
import urllib.error

from nova import whatsapp, wabridge


def make_store(registry, slot, rows):
    path = registry.database(slot)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP)")
    db.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, "
               "is_from_me BOOLEAN, PRIMARY KEY (id, chat_jid))")
    db.execute("INSERT INTO chats VALUES ('6500000001@s.whatsapp.net', 'Alex Tan', '2026-12-11 09:16:00+08:00')")
    db.execute("INSERT INTO chats VALUES ('120363@g.us', 'Family group', '2026-12-10 20:00:00+08:00')")
    db.execute("INSERT INTO chats VALUES ('status@broadcast', 'status', '2026-12-12 09:00:00+08:00')")
    for n, (chat, sender, text, mine) in enumerate(rows):
        db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)",
                   ("m%d" % n, chat, sender, text, "2026-12-11 09:%02d:00.123456789+08:00" % (10 + n), mine))
    db.commit()
    db.close()


def wa_png():
    return whatsapp.SyntheticConnector._png()


class BridgeTest(AccountsTest):
    ROWS = [("6500000001@s.whatsapp.net", "6500000001", "Dinner on Saturday?", 0),
            ("6500000001@s.whatsapp.net", "6500000001", "Yes, 7pm", 1)]

    def test_nothing_connects_until_the_risk_box_is_ticked_and_passcode_given(self):
        nova = self.nova(accept=False)
        status, data = nova.call("/api/wa/bridgestatus", {})
        self.assertEqual((status, data["risk_accepted"]), (200, False))
        self.assertIn("banned", data["accept"])
        self.assertEqual(self.add_slot(nova)[0], 409)  # refused before the box is ticked
        self.assertEqual(nova.call("/api/wa/bridgeconnect", {"slot": "account_1"})[0], 409)
        self.assertEqual(nova.call("/api/wa/bridgeriskaccept", {"risk_ack": False, "passcode": PASS})[0], 400)
        self.assertEqual(nova.call("/api/wa/bridgeriskaccept", {"risk_ack": True, "passcode": "wrong"})[0], 403)
        self.assertFalse(self.add_slot(nova)[0] == 200)
        status, data = nova.call("/api/wa/bridgeriskaccept", {"risk_ack": True, "passcode": PASS})
        self.assertEqual((status, data["risk_accepted"]), (200, True))
        self.assertEqual(self.add_slot(nova)[0], 200)  # now it works
        self.assertEqual(nova.call("/api/wa/bridgestatus", {})[1]["risk_accepted"], True)

    def add_slot(self, nova, slot="account_1", port=18081, **over):
        label = wabridge.SLOTS[slot]["label"]
        body = dict(slot=slot, port=port, risk_ack=True, passcode=PASS, confirm="PAIR " + label.upper())
        return nova.call("/api/wa/bridgeadd", dict(body, **over))

    def test_off_by_default_and_demo_until_an_account_is_added(self):
        nova = self.nova()
        self.assertTrue(nova.server.wa.connector.synthetic)
        status = nova.call("/api/wa/bridgestatus", {})[1]
        self.assertFalse(any(s["added"] for s in status["slots"]))
        self.assertIn("suspend", status["risk"])

    def test_each_account_needs_its_own_warning_passcode_and_phrase(self):
        nova = self.nova()
        self.assertEqual(self.add_slot(nova, risk_ack=False)[0], 400)
        self.assertEqual(self.add_slot(nova, passcode="wrong wrong wrong")[0], 403)
        self.assertEqual(self.add_slot(nova, confirm="PAIR ACCOUNT 2")[0], 400)  # the other account's words
        self.assertEqual(self.add_slot(nova, port=8080)[0], 400)  # someone else's bridge may be there
        self.assertEqual(self.add_slot(nova, port=80)[0], 400)
        self.assertTrue(nova.server.wa.connector.synthetic)  # nothing was added by any of those
        self.assertEqual(self.add_slot(nova)[0], 200)
        self.assertEqual(self.add_slot(nova, "account_2", port=18081)[0], 400)  # port already used
        self.assertEqual(self.add_slot(nova, "account_2", port=18082)[0], 200)

    def test_reads_only_the_ticked_chat_from_the_bridge_database(self):
        nova = self.nova()
        self.add_slot(nova)
        make_store(nova.server.bridge.registry, "account_1", self.ROWS)
        overview = nova.call("/api/wa", method="GET")[1]
        self.assertFalse(overview["synthetic"])
        chats = {c["name"]: c for c in overview["accounts"][0]["chats"]}
        self.assertTrue(chats["Family group"]["group"])
        self.assertNotIn("status@broadcast", [c["id"] for c in chats.values()])  # Status is not a chat
        self.assertFalse(any(c["selected"] for c in chats.values()))  # nothing is read until you tick
        chat = chats["Alex Tan"]["id"]
        nova.call("/api/wa/select", {"account": "account_1", "chat": chat, "allowed": True})
        texts = [m["text"] for m in nova.call("/api/wa/messages", {"account": "account_1", "chat": chat})[1]["messages"]]
        self.assertEqual(texts, ["Dinner on Saturday?", "Yes, 7pm"])
        self.assertEqual(nova.call("/api/wa/messages", {"account": "account_1", "chat": "120363@g.us"})[0], 403)

    def test_account_2_is_never_opened_read_stored_summarised_or_sent_from(self):
        nova = self.nova()
        self.add_slot(nova, "account_2", port=18082)
        make_store(nova.server.bridge.registry, "account_2", self.ROWS)
        with mock.patch("sqlite3.connect", side_effect=AssertionError("Account 2's database was opened")):
            overview = nova.call("/api/wa", method="GET")[1]
            account = overview["accounts"][0]
            self.assertEqual((account["restricted"], account["chats"]), (True, []))
            self.assertEqual(nova.call("/api/wa/select", {"account": "account_2", "chat": "6500000001@s.whatsapp.net",
                                                          "allowed": True})[0], 404)
            self.assertNotIn("Dinner", json.dumps(nova.call("/api/wa/summary", {"account": "account_2"})))
        with self.assertRaises(whatsapp.NotSent):
            nova.server.wa.connector.send("account_2", "6500000001@s.whatsapp.net", "hi", "k")
        self.assertFalse(list(nova.dir.rglob("account_2.vault")))  # nothing of it stored

    def test_sending_goes_to_this_accounts_own_bridge_port_only_and_failures_are_clear(self):
        nova = self.nova()
        self.add_slot(nova)
        seen = []

        class Reply:
            def __init__(self, ok): self.ok = ok
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"success": self.ok}).encode()

        connector = wabridge.BridgeConnector(nova.server.bridge.registry,
                                             lambda request, timeout: seen.append((request.full_url, request.data)) or Reply(True))
        connector.send("account_1", "6500000001@s.whatsapp.net", "Yes, 7pm", "k")
        self.assertEqual(seen[0][0], "http://127.0.0.1:18081/api/send")
        self.assertEqual(json.loads(seen[0][1]), {"recipient": "6500000001@s.whatsapp.net", "message": "Yes, 7pm"})
        refused = wabridge.BridgeConnector(nova.server.bridge.registry, lambda r, timeout: (_ for _ in ()).throw(
            urllib.error.URLError(ConnectionRefusedError())))
        with self.assertRaises(whatsapp.NotSent):
            refused.send("account_1", "x", "hi", "k")
        timeout = wabridge.BridgeConnector(nova.server.bridge.registry, lambda r, timeout: (_ for _ in ()).throw(
            urllib.error.URLError(TimeoutError())))
        with self.assertRaises(urllib.error.URLError):  # may have gone: never claimed as "not sent"
            timeout.send("account_1", "x", "hi", "k")
        no = wabridge.BridgeConnector(nova.server.bridge.registry, lambda r, timeout: Reply(False))
        with self.assertRaises(whatsapp.NotSent):
            no.send("account_1", "x", "hi", "k")

    def media_store(self, nova, slot="account_1"):
        registry = nova.server.bridge.registry
        path = registry.database(slot)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP)")
        db.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, "
                   "is_from_me BOOLEAN, media_type TEXT, filename TEXT, url TEXT, media_key BLOB, file_sha256 BLOB, "
                   "file_enc_sha256 BLOB, file_length INTEGER, PRIMARY KEY (id, chat_jid))")
        chat = "6500000001@s.whatsapp.net"
        db.execute("INSERT INTO chats VALUES (?, 'Alex Tan', '2026-12-11 09:16:00+08:00')", (chat,))
        rows = [("t1", "hello", None, None, None), ("p1", "", "image", "image_1.png", 90),
                ("d1", "", "document", "../../evil.pdf", 90), ("v1", "", "voice-x", "x", 1)]
        for n, (ident, text, kind, name, size) in enumerate(rows):
            db.execute("INSERT INTO messages (id, chat_jid, sender, content, timestamp, is_from_me, media_type, filename, "
                       "file_length) VALUES (?, ?, '6500000001', ?, ?, 0, ?, ?, ?)",
                       (ident, chat, text, "2026-12-11 09:%02d:00.1+08:00" % (10 + n), kind, name, size))
        db.commit()
        db.close()
        return chat, registry.folder(slot) / "store"

    def test_pictures_are_listed_but_fetched_only_when_asked_and_only_from_the_bridge_folder(self):
        nova = self.nova()
        self.add_slot(nova)
        chat, store = self.media_store(nova)
        nova.call("/api/wa/select", {"account": "account_1", "chat": chat, "allowed": True})
        messages = nova.call("/api/wa/messages", {"account": "account_1", "chat": chat})[1]["messages"]
        self.assertEqual([(m["text"], m.get("media", {}).get("type")) for m in messages],
                         [("hello", None), ("", "image"), ("", "document"), ("", "document")])  # unknown kinds are files
        self.assertNotIn("/", messages[2]["media"]["name"])
        asked = []
        png = wa_png()
        saved = store / chat / "image_1.png"

        class Reply:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return json.dumps({"success": True, "path": str(saved)}).encode()

        def bridge(request, timeout):
            asked.append(json.loads(request.data))
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(png)
            return Reply()
        nova.server.wa.connector = wabridge.BridgeConnector(nova.server.bridge.registry, bridge)
        self.assertEqual(asked, [])  # listing fetched nothing
        from urllib.parse import urlencode
        def fetch(ident, headers=None):
            return nova.raw("/api/wa/file?" + urlencode({"account": "account_1", "chat": chat, "id": ident}), headers=headers)
        status, body, reply = fetch("p1")
        self.assertEqual((status, body, reply.getheader("Content-Type")), (200, png, "image/png"))
        self.assertEqual(asked, [{"message_id": "p1", "chat_jid": chat}])
        self.assertEqual(reply.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(fetch("p1")[0], 200)
        self.assertEqual(len(asked), 1)  # already saved: not fetched twice
        status, part, reply = fetch("p1", {"Range": "bytes=0-7"})  # video needs ranges; the same code serves them
        self.assertEqual((status, part, reply.getheader("Content-Range")), (206, png[:8], "bytes 0-7/%d" % len(png)))
        self.assertEqual(fetch("p1", {"Range": "bytes=9999-"})[0], 416)
        for bad in ("d1", "v1", "nope", "../x"):  # files, unknown kinds, other ids
            self.assertGreaterEqual(fetch(bad)[0], 400)
        # a bridge that points outside its own folder, or a file that is not really a picture, is refused
        elsewhere = nova.dir / "outside.png"
        elsewhere.write_bytes(png)
        saved.unlink()
        saved.symlink_to(elsewhere)
        self.assertEqual(fetch("p1")[0], 409)
        saved.unlink()
        saved.write_bytes(b"<html>not a picture</html>")
        self.assertEqual(fetch("p1")[0], 415)
        nova.server.customer = True  # customer builds never reach WhatsApp at all
        self.assertEqual(fetch("p1")[0], 403)

    def test_account_2_never_fetches_or_sends_media(self):
        nova = self.nova()
        self.add_slot(nova, "account_2", port=18082)
        chat, _ = self.media_store(nova, "account_2")
        with self.assertRaises(whatsapp.WhatsAppError):
            nova.server.wa.connector.media("account_2", chat, "p1")
        with self.assertRaises(whatsapp.NotSent):
            nova.server.wa.connector.send("account_2", chat, "", "k", media={"path": "/x.png", "kind": "image"})

    def test_media_goes_to_the_bridge_as_a_path_with_the_caption(self):
        nova = self.nova()
        self.add_slot(nova)
        seen = []

        class Reply:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"success": True}).encode()

        connector = wabridge.BridgeConnector(nova.server.bridge.registry,
                                             lambda request, timeout: seen.append((json.loads(request.data), timeout)) or Reply())
        connector.send("account_1", "6500000001@s.whatsapp.net", "look", "k", media={"path": "/x/a.png", "kind": "image"})
        self.assertEqual(seen[0][0], {"recipient": "6500000001@s.whatsapp.net", "message": "look", "media_path": "/x/a.png"})
        self.assertGreater(seen[0][1], 20)  # video takes longer than a text

    def test_customer_installations_cannot_use_it(self):
        nova = self.nova(customer=True)
        self.assertEqual(self.add_slot(nova)[0], 403)
        self.assertTrue(nova.server.wa.connector.synthetic)

    def test_removing_returns_to_the_demo(self):
        nova = self.nova()
        self.add_slot(nova)
        nova.call("/api/wa/bridgeremove", {"slot": "account_1"})
        self.assertTrue(nova.server.wa.connector.synthetic)


class DashboardTest(AccountsTest):
    def get(self, nova):
        return nova.call("/api/dashboard", method="GET")

    def test_reports_real_state_and_never_claims_unbuilt_features(self):
        nova = self.nova()
        status, d = self.get(nova)
        self.assertEqual(status, 200)
        self.assertEqual(d["edition"], "Personal")
        self.assertEqual(d["cards"]["accounts"]["added"], 0)
        self.assertTrue(d["cards"]["accounts"]["demo"])
        states = {c["text"]: c["state"] for c in d["capabilities"]}
        self.assertEqual(states["Notifications for new WhatsApp messages (Off, Private or Full)"], "partial")  # never tried on a real account
        self.assertEqual(states["Reply directly from a notification banner"], "not_built")
        self.assertEqual((d["style"], d["notify"]), (None, "off"))  # nothing is switched on until you choose
        self.assertFalse(d["release"]["ready"])
        slots = {s["id"]: s for s in d["cards"]["accounts"]["slots"]}
        self.assertTrue(slots["account_2"]["restricted"])

    def test_bridge_state_follows_what_is_added_and_nothing_private_is_shown(self):
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=48731, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        d = self.get(nova)[1]
        self.assertEqual(d["cards"]["accounts"]["added"], 1)
        self.assertFalse(d["cards"]["accounts"]["slots"][0]["bridge_running"])  # nothing listens on 48731
        self.assertNotIn(PASS, json.dumps(d))

    def test_customer_edition_shows_whatsapp_off(self):
        d = self.get(self.nova(customer=True))[1]
        self.assertEqual((d["edition"], d["cards"]["accounts"]["customer"], d["cards"]["accounts"]["slots"]),
                         ("Customer", True, []))


class DashboardEmailTest(AccountsTest):
    def test_dashboard_stops_saying_demo_once_email_is_connected(self):
        nova = self.nova()
        names = lambda: {s["name"]: s["state"] for s in nova.call("/api/dashboard", method="GET")[1]["services"]}
        self.assertEqual(names()["Email"], "demo")
        self.assertEqual(self.add(nova)[0], 200)
        nova.server.health._cached = (0, None)  # skip the 5-second cache
        self.assertNotEqual(names()["Email"], "demo")


class SearchKeyTest(AccountsTest):
    KEY = "tvly-" + "a1b2c3d4e5f6g7h8i9j0"

    def test_save_and_remove_a_search_key_from_the_window(self):
        nova = self.nova()
        self.assertFalse(nova.call("/api/accounts/status")[1]["search"]["has_key"])
        self.assertEqual(nova.call("/api/accounts/searchkey", {"key": self.KEY, "passcode": "wrong wrong wrong"})[0], 403)
        self.assertEqual(nova.call("/api/accounts/searchkey", {"key": "not-a-key", "passcode": PASS})[0], 400)
        code, status = nova.call("/api/accounts/searchkey", {"key": self.KEY, "passcode": PASS})
        self.assertEqual(code, 200)
        self.assertEqual((status["search"]["has_key"], status["search"]["provider"]), (True, "DuckDuckGo (free web search), or Tavily if it refuses"))
        self.assertNotIn(self.KEY, json.dumps(status))  # never shown again
        self.assertNotIn(self.KEY, json.dumps(nova.call("/api/settings", method="GET")[1]))
        nova.call("/api/accounts/searchkeyremove", {})
        self.assertFalse(nova.call("/api/accounts/status")[1]["search"]["has_key"])


class QuietTest(unittest.TestCase):
    def test_no_alerts_switch_silences_notifications(self):
        from nova import platforms
        calls = []
        with mock.patch.dict("os.environ", {"NOVA_NO_ALERTS": "1"}):
            self.assertFalse(platforms.notify("NOVA", "Locked", "x", run=lambda *a, **k: calls.append(a)))
        self.assertEqual(calls, [])


class ContactNameTest(AccountsTest):
    def test_private_ids_show_contact_names_or_unknown_never_a_long_number(self):
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        registry = nova.server.bridge.registry
        make_store(registry, "account_1", [])
        db = sqlite3.connect(registry.database("account_1"))
        for jid in ("111111111111111@lid", "222222222222222@lid", "333333333333333@lid", "6500000002@s.whatsapp.net"):
            db.execute("INSERT INTO chats VALUES (?, ?, '2026-12-11 09:00:00+08:00')", (jid, jid.split("@")[0]))
        db.commit()
        db.close()
        ids = sqlite3.connect(registry.folder("account_1") / "store" / "whatsapp.db")
        ids.execute("CREATE TABLE whatsmeow_contacts (our_jid TEXT, their_jid TEXT, first_name TEXT, full_name TEXT, "
                    "push_name TEXT, business_name TEXT)")
        ids.execute("CREATE TABLE whatsmeow_lid_map (lid TEXT, pn TEXT)")
        ids.execute("INSERT INTO whatsmeow_lid_map VALUES ('111111111111111', '6500000003')")
        ids.execute("INSERT INTO whatsmeow_lid_map VALUES ('333333333333333', '6500000004')")
        ids.execute("INSERT INTO whatsmeow_contacts VALUES ('me', '6500000003@s.whatsapp.net', 'Sam', 'Sam Lee', '', '')")
        ids.execute("INSERT INTO whatsmeow_contacts VALUES ('me', '6500000002@s.whatsapp.net', '', '', 'Jo', '')")
        ids.commit()
        ids.close()
        names = {c["id"]: c["name"] for c in nova.server.wa.connector.chats("account_1")}
        self.assertEqual(names["111111111111111@lid"], "Sam Lee")
        self.assertEqual(names["6500000002@s.whatsapp.net"], "Jo")
        self.assertEqual(names["222222222222222@lid"], "Unknown contact (…2222)")  # no number known either
        self.assertEqual(names["333333333333333@lid"], "+6500000004")  # number known, no name: show the number
        self.assertEqual(names["6500000001@s.whatsapp.net"], "Alex Tan")  # saved names are kept
        self.assertEqual(names["120363@g.us"], "Family group")


class BorrowedNamesTest(unittest.TestCase):
    def test_a_number_takes_the_name_your_other_account_has_for_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve() / "data"
            data.mkdir()
            registry = wabridge.Registry(data)
            registry.save({"account_1": {"port": 18081}, "account_2": {"port": 18082, "access": True}})
            for slot, rows in (("account_1", [("6500000009@s.whatsapp.net", "Jo Lim"), ("6500000010@s.whatsapp.net", "6500000010")]),
                               ("account_2", [("6500000009@s.whatsapp.net", "6500000009"), ("6500000011@s.whatsapp.net", "6500000011")])):
                path = registry.database(slot)
                path.parent.mkdir(parents=True)
                db = sqlite3.connect(path)
                db.execute("CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP)")
                db.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, "
                           "is_from_me BOOLEAN, PRIMARY KEY (id, chat_jid))")
                for jid, name in rows:
                    db.execute("INSERT INTO chats VALUES (?, ?, '2026-12-11 09:00:00+08:00')", (jid, name))
                db.commit()
                db.close()
            connector = wabridge.BridgeConnector(registry)
            second = {c["id"]: c["name"] for c in connector.chats("account_2")}
            self.assertEqual(second["6500000009@s.whatsapp.net"], "Jo Lim")  # saved on the other phone
            self.assertEqual(second["6500000011@s.whatsapp.net"], "+6500000011")  # nobody knows this one
            first = {c["id"]: c["name"] for c in connector.chats("account_1")}
            self.assertEqual(first["6500000010@s.whatsapp.net"], "+6500000010")

    def test_group_messages_name_the_sender(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve() / "data"
            data.mkdir()
            registry = wabridge.Registry(data)
            registry.save({"account_1": {"port": 18081}})
            path = registry.database("account_1")
            path.parent.mkdir(parents=True)
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP)")
            db.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, "
                       "is_from_me BOOLEAN, PRIMARY KEY (id, chat_jid))")
            db.execute("INSERT INTO chats VALUES ('120363@g.us', 'Club', '2026-12-11 09:00:00+08:00')")
            for n, sender in enumerate(("111111111111111", "222222222222222", "333333333333333")):
                db.execute("INSERT INTO messages VALUES (?, '120363@g.us', ?, 'hi', ?, 0)",
                           ("g%d" % n, sender, "2026-12-11 09:0%d:00+08:00" % n))
            db.commit()
            db.close()
            session = sqlite3.connect(path.parent / "whatsapp.db")
            session.execute("CREATE TABLE whatsmeow_contacts (their_jid TEXT, first_name TEXT, full_name TEXT, "
                            "push_name TEXT, business_name TEXT)")
            session.execute("CREATE TABLE whatsmeow_lid_map (lid TEXT, pn TEXT)")
            session.execute("INSERT INTO whatsmeow_contacts VALUES ('111111111111111@lid', '', '', 'Jo Lim', '')")
            session.execute("INSERT INTO whatsmeow_lid_map VALUES ('222222222222222', '6500000012')")
            session.commit()
            session.close()
            connector = wabridge.BridgeConnector(registry)
            found = connector.messages("account_1", "120363@g.us")  # an older store: no reactions table
            self.assertEqual([m["sender"] for m in found], ["Jo Lim", "+6500000012", "Group member (…3333)"])
            self.assertNotIn("reactions", found[0])
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE reactions (chat_jid TEXT, message_id TEXT, sender TEXT, emoji TEXT)")
            db.executemany("INSERT INTO reactions VALUES ('120363@g.us', 'g0', ?, '👍')", [("a",), ("b",)])
            db.commit()
            db.close()
            self.assertEqual(connector.messages("account_1", "120363@g.us")[0]["reactions"], ["👍", "👍"])
            connector.delete_chat("account_1", "120363@g.us")
            db = sqlite3.connect(path)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reactions").fetchone()[0], 0)  # deleted with the chat
            db.close()

    def test_a_view_only_account_is_never_used_for_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve() / "data"
            data.mkdir()
            registry = wabridge.Registry(data)
            registry.save({"account_1": {"port": 18081}, "account_2": {"port": 18082}})  # account 2: view only
            for slot, rows in (("account_1", [("6500000009@s.whatsapp.net", "6500000009")]),
                               ("account_2", [("6500000009@s.whatsapp.net", "Jo Lim")])):
                path = registry.database(slot)
                path.parent.mkdir(parents=True)
                db = sqlite3.connect(path)
                db.execute("CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP)")
                db.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, "
                           "is_from_me BOOLEAN, PRIMARY KEY (id, chat_jid))")
                for jid, name in rows:
                    db.execute("INSERT INTO chats VALUES (?, ?, '2026-12-11 09:00:00+08:00')", (jid, name))
                db.commit()
                db.close()
            names = {c["id"]: c["name"] for c in wabridge.BridgeConnector(registry).chats("account_1")}
            self.assertEqual(names["6500000009@s.whatsapp.net"], "+6500000009")  # account 2 stays unread


class UnreadProxyTest(AccountsTest):
    def test_answered_and_old_chats_are_quiet_and_waiting_chats_count(self):
        import datetime
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        registry = nova.server.bridge.registry
        make_store(registry, "account_1", [])
        today = datetime.date.today()
        def stamp(days, minute):
            return "%s 09:%02d:00.1+08:00" % (today - datetime.timedelta(days=days), minute)
        db = sqlite3.connect(registry.database("account_1"))
        rows = [("waiting@s.whatsapp.net", 0, stamp(1, 1)), ("waiting@s.whatsapp.net", 0, stamp(1, 2)),
                ("answered@s.whatsapp.net", 0, stamp(1, 1)), ("answered@s.whatsapp.net", 1, stamp(1, 5)),
                ("old@s.whatsapp.net", 0, stamp(30, 1))]
        for n, (chat, mine, when) in enumerate(rows):
            db.execute("INSERT OR IGNORE INTO chats VALUES (?, ?, ?)", (chat, chat.split("@")[0], when))
            db.execute("INSERT INTO messages VALUES (?, ?, 'x', 'hello', ?, ?)", ("u%d" % n, chat, when, mine))
        db.commit()
        db.close()
        unread = {c["id"].split("@")[0]: c["unread"] for c in nova.server.wa.connector.chats("account_1")}
        self.assertEqual((unread["waiting"], unread["answered"], unread["old"]), (2, 0, 0))
        listed = {c["id"].split("@")[0]: c["waiting"] for c in nova.server.wa.connector.chats("account_1")}
        self.assertEqual((listed["waiting"], listed["answered"]), (True, False))
        found = nova.server.wa.connector.find
        self.assertEqual(len(found("account_1", "waiting@s.whatsapp.net", "HELL")), 2)
        self.assertEqual(found("account_1", "waiting@s.whatsapp.net", "h_llo"), [])


class GroupListTest(AccountsTest):
    def test_groups_are_listed_by_their_real_latest_message_and_never_fall_off(self):
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        registry = nova.server.bridge.registry
        make_store(registry, "account_1", [])
        db = sqlite3.connect(registry.database("account_1"))
        for n in range(320):
            db.execute("INSERT INTO chats VALUES (?, ?, '2026-12-12 09:00:00+08:00')", ("%d@s.whatsapp.net" % n, "p"))
        db.execute("INSERT INTO chats VALUES ('old@g.us', 'Quiet group', '2025-01-01 09:00:00+08:00')")
        db.execute("INSERT INTO chats VALUES ('busy@g.us', 'Busy group', '2025-01-01 09:00:00+08:00')")
        db.execute("INSERT INTO messages VALUES ('b', 'busy@g.us', 'x', 'hi', '2026-12-13 09:00:00+08:00', 0)")
        db.commit()
        db.close()
        chats = nova.server.wa.connector.chats("account_1")
        self.assertEqual(chats[0]["name"], "Busy group")
        self.assertIn("Quiet group", [c["name"] for c in chats])


class TwinChatTest(AccountsTest):
    def test_one_person_saved_under_number_and_private_id_is_listed_once(self):
        import datetime
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        registry = nova.server.bridge.registry
        make_store(registry, "account_1", [])
        day = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        number, private = "6500000009@s.whatsapp.net", "999999999999999@lid"
        db = sqlite3.connect(registry.database("account_1"))
        for n, (chat, mine, minute) in enumerate(((private, 0, 1), (number, 1, 2))):
            db.execute("INSERT INTO chats VALUES (?, 'Bei', ?)", (chat, "%s 09:0%d:00+08:00" % (day, minute)))
            db.execute("INSERT INTO messages VALUES (?, ?, 'x', 'hello', ?, ?)",
                       ("t%d" % n, chat, "%s 09:0%d:00+08:00" % (day, minute), mine))
        db.commit()
        db.close()
        ids = sqlite3.connect(registry.folder("account_1") / "store" / "whatsapp.db")
        ids.execute("CREATE TABLE whatsmeow_contacts (our_jid TEXT, their_jid TEXT, first_name TEXT, full_name TEXT, "
                    "push_name TEXT, business_name TEXT)")
        ids.execute("CREATE TABLE whatsmeow_lid_map (lid TEXT, pn TEXT)")
        ids.execute("INSERT INTO whatsmeow_lid_map VALUES ('999999999999999', '6500000009')")
        ids.commit()
        ids.close()
        connector = nova.server.wa.connector
        listed = [c for c in connector.chats("account_1") if c["name"] == "Bei"]
        self.assertEqual([(c["id"], c["unread"], c["waiting"]) for c in listed], [(number, 0, False)])
        for either in (number, private):
            self.assertEqual(len(connector.messages("account_1", either)), 2)
        self.assertEqual(connector.delete_chat("account_1", number), 2)
        self.assertNotIn("Bei", [c["name"] for c in connector.chats("account_1")])


class NoCalendarTest(AccountsTest):
    def test_with_real_email_and_no_calendar_there_are_no_made_up_events(self):
        nova = self.nova()
        self.assertTrue(nova.server.calendar.connector.synthetic)  # a fresh install still shows the demo
        self.assertEqual(self.add(nova)[0], 200)
        self.assertTrue(nova.call("/api/settings", method="GET")[1]["calendar"]["off"])
        agenda = nova.server.calendar.agenda()
        self.assertEqual((agenda["today"], agenda["upcoming"], agenda["synthetic"]), ([], [], False))


class GoogleCalendarTest(AccountsTest):
    ITEMS = [{"id": "e1", "summary": "Supplier visit", "start": {"dateTime": "2026-12-20T02:00:00Z"},
              "end": {"dateTime": "2026-12-20T03:00:00Z"}},
             {"id": "e2", "summary": "Weekly", "recurringEventId": "w", "start": {"dateTime": "2026-12-20T10:00:00+08:00"},
              "end": {"dateTime": "2026-12-20T11:00:00+08:00"}},
             {"id": "e3", "summary": "Leave", "start": {"date": "2026-12-21"}, "end": {"date": "2026-12-22"}},
             {"id": "e4", "summary": "Declined", "start": {"date": "2026-12-21"}, "end": {"date": "2026-12-22"},
              "attendees": [{"self": True, "responseStatus": "declined"}]}]

    def test_events_are_read_in_local_time_and_cannot_be_changed(self):
        import datetime
        from nova import calendars, gcalendar

        def fetch(token, path, query):
            if path == "/users/me/calendarList":
                return {"items": [{"id": "me@example.com", "summary": "Me", "primary": True},
                                  {"id": "hidden", "summary": "Other"}]}
            self.assertEqual((path, query["singleEvents"]), ("/calendars/me%40example.com/events", "true"))
            return {"items": self.ITEMS}
        google = gcalendar.GoogleCalendar("unused", fetch=fetch)
        with mock.patch.object(gcalendar.gtasks, "calendar_access", lambda data: "token"):
            found = google.events(datetime.datetime(2026, 12, 20), datetime.datetime(2026, 12, 30))
        self.assertEqual([(e["title"], e["start"], e["all_day"], e["repeats"]) for e in found],
                         [("Supplier visit", "2026-12-20 10:00", False, False),
                          ("Weekly", "2026-12-20 10:00", False, True), ("Leave", "2026-12-21 00:00", True, False)])
        self.assertEqual(found[2]["end"], "2026-12-21 23:59")
        with self.assertRaises(calendars.CalendarError):
            google.cancel(found[0])

    def test_signing_in_connects_it_and_needs_the_passcode_and_the_permission(self):
        from nova import gtasks
        nova = self.nova()
        gtasks.save_client(nova.server.store.directory, "1234567890-abc.apps.googleusercontent.com", "s" * 20)
        self.assertEqual(nova.call("/api/accounts/gcalendar", {"passcode": "wrong wrong wrong"})[0], 403)
        url = nova.call("/api/accounts/gcalendar", {"passcode": PASS})[1]["url"]
        self.assertIn("calendar.readonly", url)
        state = url.split("state=")[1].split("&")[0]
        with mock.patch.object(gtasks, "_post_form", lambda u, f: {"refresh_token": "r", "scope": gtasks.SCOPE_CALENDAR}):
            self.assertEqual(gtasks.finish(nova.server.store.directory, state, "code"), "calendar")
        nova.server.accounts.use_google_calendar()
        self.assertEqual(nova.server.calendar.connector.name, "Google Calendar")
        self.assertFalse(gtasks.status(nova.server.store.directory)["connected"])  # Tasks is a separate sign-in
        self.assertEqual(nova.call("/api/accounts/allowchanges", {"passcode": PASS, "approved": True})[0], 400)
        nova.call("/api/accounts/remove", {"target": "calendar"})
        self.assertFalse((nova.server.store.directory / gtasks.CALENDAR_FILE).exists())


class ModesAndNotifierTest(AccountsTest):
    class Stub(whatsapp.Connector):
        synthetic = False

        def __init__(self):
            self.rows = [{"id": "m1", "sender": "Sam", "mine": False, "time": "t", "text": "Old one"}]

        def accounts(self):
            return [{"id": "account_1", "label": "Account 1", "number": "x", "restricted": False},
                    {"id": "account_2", "label": "Account 2", "number": "x", "restricted": True}]

        def chats(self, account):
            return [{"id": "c1", "name": "Sam", "group": False, "unread": 0}] if account == "account_1" else []

        def messages(self, account, chat):
            if account != "account_1":
                raise AssertionError("Account 2 must never be read")
            return list(self.rows)

    def test_notifier_is_off_by_default_quiet_about_history_and_never_reads_account_2(self):
        nova = self.nova()
        stub = self.Stub()
        nova.server.wa.connector = stub
        shown = []
        nova.server.notifier.notify = lambda *args: shown.append(args)
        with mock.patch.object(nova.server.wa, "_load", return_value={"selected": {"c1": []}}):
            self.assertEqual(nova.server.notifier.poll(b"k"), 0)  # off by default
            self.assertEqual(nova.call("/api/wa/notifyset", {"mode": "loud"})[0], 400)
            nova.call("/api/wa/notifyset", {"mode": "private"})
            nova.server.notifier.poll(b"k")  # first look only remembers where it is
            self.assertEqual(shown, [])
            stub.rows += [{"id": "m2", "sender": "Sam", "mine": False, "time": "t", "text": "Secret plan at 7"},
                          {"id": "m3", "sender": "Me", "mine": True, "time": "t", "text": "ok"}]
            nova.server.notifier.poll(b"k")
            self.assertEqual(len(shown), 1)
            self.assertNotIn("Secret", " ".join(shown[0]))  # private mode shows no text
            nova.call("/api/wa/notifyset", {"mode": "full"})
            stub.rows.append({"id": "m4", "sender": "Sam", "mine": False, "time": "t", "text": "Secret plan at 7"})
            nova.server.notifier.poll(b"k")
            self.assertIn("Secret plan", " ".join(shown[1]))
            nova.server.notifier.poll(b"k")
            self.assertEqual(len(shown), 2)  # nothing new, nothing shown

    def test_notifier_does_nothing_for_the_demo_connector(self):
        nova = self.nova()
        nova.call("/api/wa/notifyset", {"mode": "full"})
        shown = []
        nova.server.notifier.notify = lambda *args: shown.append(args)
        self.assertEqual(nova.server.notifier.poll(b"k"), 0)
        self.assertEqual(shown, [])

    def test_style_changes_the_prompt_only_when_chosen(self):
        from nova.server import build_prompt
        nova = self.nova()
        self.assertEqual(nova.server.preferences.style_note(), "")
        self.assertEqual(nova.call("/api/wa/styleset", {"style": "work"})[0], 400)
        status, state = nova.call("/api/wa/styleset", {"style": "personal"})
        self.assertEqual((status, state["style"]), (200, "personal"))
        self.assertEqual(nova.call("/api/wa/styleset", {"style": "business"})[0], 400)  # DORA was removed
        messages, _ = build_prompt([], "hello", (), nova.server.preferences.style_note())
        self.assertIn("warm and proactive", messages[0]["content"])
        nova.call("/api/wa/styleset", {"style": ""})
        self.assertEqual(nova.server.preferences.style_note(), "")

    def test_chat_answers_new_email_questions_from_the_inbox_without_the_model(self):
        import re as _re
        from nova.server import EMAIL_ASK
        for yes in ("Do I have any new emails?", "check my inbox", "show unread mail", "有新邮件吗"):
            self.assertTrue(EMAIL_ASK.search(yes), yes)
        for no in ("What time is it now?", "Remind me to email Sam", "write an email to Sam"):
            self.assertFalse(EMAIL_ASK.search(no), no)
        nova = self.nova()
        cid = nova.call("/api/conversations", {})[1]["id"]
        link = HTTPConnection("127.0.0.1", nova.server.server_address[1], timeout=20)
        self.addCleanup(link.close)
        link.request("POST", "/api/chat", json.dumps({"conversation_id": cid, "message": "Do I have any new emails?"}),
                     {"Content-Type": "application/json", "Cookie": nova.cookie})
        reply = link.getresponse()
        text = "".join(json.loads(line).get("text", "") for line in reply.read().decode().splitlines() if line)
        self.assertIn("unread", text)
        self.assertIn("Demo mail", text)  # honest about being the demo inbox


class Account2AccessTest(AccountsTest):
    PHRASE = "READ AND REPLY ON ACCOUNT 2"

    def setup_slot(self, nova):
        nova.call("/api/wa/bridgeadd", dict(slot="account_2", port=18082, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 2"))
        make_store(nova.server.bridge.registry, "account_2", [("6500000001@s.whatsapp.net", "6500000001", "Hi", 0)])

    def access(self, nova, **over):
        body = dict(slot="account_2", allow=True, risk_ack=True, passcode=PASS, confirm=self.PHRASE)
        return nova.call("/api/wa/bridgeaccess", dict(body, **over))

    def test_account_2_stays_view_only_until_the_owner_switches_it_on_with_passcode_and_words(self):
        nova = self.nova()
        self.setup_slot(nova)
        connector = nova.server.wa.connector
        self.assertEqual(connector.chats("account_2"), [])
        self.assertEqual(self.access(nova, passcode="wrong wrong wrong")[0], 403)
        self.assertEqual(self.access(nova, confirm="yes")[0], 400)
        self.assertEqual(self.access(nova, risk_ack=False)[0], 400)
        self.assertEqual(connector.chats("account_2"), [])  # none of those opened it
        self.assertEqual(self.access(nova)[0], 200)
        self.assertTrue(connector.chats("account_2"))
        chat = "6500000001@s.whatsapp.net"
        nova.call("/api/wa/select", {"account": "account_2", "chat": chat, "allowed": True})
        texts = [m["text"] for m in nova.call("/api/wa/messages", {"account": "account_2", "chat": chat})[1]["messages"]]
        self.assertEqual(texts, ["Hi"])
        self.assertTrue((nova.server.wa.directory / "account_2.vault").exists())

    def test_switching_it_off_again_closes_it_and_deletes_what_nova_kept(self):
        nova = self.nova()
        self.setup_slot(nova)
        self.access(nova)
        chat = "6500000001@s.whatsapp.net"
        nova.call("/api/wa/select", {"account": "account_2", "chat": chat, "allowed": True})
        status, _ = nova.call("/api/wa/bridgeaccess", {"slot": "account_2", "allow": False, "passcode": PASS})
        self.assertEqual(status, 200)
        self.assertEqual(nova.server.wa.connector.chats("account_2"), [])
        self.assertFalse((nova.server.wa.directory / "account_2.vault").exists())
        self.assertIn(nova.call("/api/wa/messages", {"account": "account_2", "chat": chat})[0], (403, 404))  # refused

    def test_only_the_owner_account_slot_that_starts_restricted_has_this_switch(self):
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        self.assertEqual(self.access(nova, slot="account_1")[0], 400)
        self.assertEqual(self.access(nova)[0], 400)  # account 2 not added yet


class MarkReadTest(AccountsTest):
    def test_opening_a_chat_marks_it_read_until_something_newer_arrives(self):
        import datetime
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        registry = nova.server.bridge.registry
        make_store(registry, "account_1", [])
        day = datetime.date.today() - datetime.timedelta(days=1)
        chat = "waiting@s.whatsapp.net"

        def add(n, when, text="hello"):
            db = sqlite3.connect(registry.database("account_1"))
            db.execute("INSERT OR IGNORE INTO chats VALUES (?, 'Pat', ?)", (chat, "%s 09:00:00.1+08:00" % day))
            db.execute("INSERT INTO messages VALUES (?, ?, 'Pat', ?, ?, 0)", (n, chat, text, "%s %s.1+08:00" % (day, when)))
            db.commit()
            db.close()

        def unread():
            overview = nova.call("/api/wa", method="GET")[1]
            return {c["id"]: c for c in overview["accounts"][0]["chats"]}[chat]["unread"]

        add("a", "09:01:00")
        add("b", "09:02:00")
        self.assertEqual(unread(), 2)
        nova.call("/api/wa/select", {"account": "account_1", "chat": chat, "allowed": True})
        nova.call("/api/wa/messages", {"account": "account_1", "chat": chat})  # opening it
        self.assertEqual(unread(), 0)
        add("c", "09:30:00", "are you there?")
        self.assertEqual(unread(), 1)  # only the new one counts


class RenameAccountTest(AccountsTest):
    def test_an_account_can_be_named_and_reset_and_the_rules_follow_the_slot_not_the_name(self):
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot="account_2", port=18082, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 2"))
        self.assertEqual(nova.call("/api/wa/bridgerename", {"slot": "account_1", "name": "x"})[0], 400)  # not added
        self.assertEqual(nova.call("/api/wa/bridgerename", {"slot": "account_2", "name": "<b>x</b>"})[0], 400)
        status, data = nova.call("/api/wa/bridgerename", {"slot": "account_2", "name": "6500000002"})
        self.assertEqual(status, 200)
        names = {a["id"]: a["label"] for a in nova.server.wa.connector.accounts()}
        self.assertEqual(names["account_2"], "6500000002")
        self.assertTrue(nova.server.wa.connector.accounts()[0]["restricted"])  # renamed, still view only
        nova.call("/api/wa/bridgerename", {"slot": "account_2", "name": ""})
        self.assertEqual({a["id"]: a["label"] for a in nova.server.wa.connector.accounts()}["account_2"], "Account 2")


class DeleteMessagesTest(AccountsTest):
    CHAT = "6500000001@s.whatsapp.net"

    def ready(self, slot="account_1", port=18081):
        nova = self.nova()
        nova.call("/api/wa/bridgeadd", dict(slot=slot, port=port, risk_ack=True, passcode=PASS,
                                            confirm="PAIR " + slot.replace("_", " ").upper()))
        make_store(nova.server.bridge.registry, slot, [(self.CHAT, "6500000001", "Dinner?", 0),
                                                       ("120363@g.us", "Sam", "Group note", 0)])
        return nova

    def count(self, nova, slot="account_1", chat=None):
        db = sqlite3.connect(nova.server.bridge.registry.database(slot))
        try:
            return db.execute("SELECT COUNT(*) FROM messages WHERE chat_jid = ?", (chat or self.CHAT,)).fetchone()[0]
        finally:
            db.close()

    def test_delete_needs_confirmation_a_ticked_chat_and_removes_only_that_chat(self):
        nova = self.ready()
        ask = {"account": "account_1", "chat": self.CHAT}
        self.assertEqual(nova.call("/api/wa/delete", dict(ask, confirm=True))[0], 403)  # not ticked
        nova.call("/api/wa/select", dict(ask, allowed=True))
        self.assertEqual(nova.call("/api/wa/delete", ask)[0], 400)  # no confirmation
        self.assertEqual(nova.call("/api/wa/delete", dict(ask, confirm="yes"))[0], 400)  # must be exactly true
        self.assertEqual(self.count(nova), 1)
        status, data = nova.call("/api/wa/delete", dict(ask, confirm=True))
        self.assertEqual((status, data["deleted"]), (200, 1))
        self.assertEqual(self.count(nova), 0)
        self.assertIn(nova.call("/api/wa/messages", ask)[0], (403, 404))  # gone: NOVA reads nothing of it
        overview = nova.call("/api/wa", method="GET")[1]
        self.assertNotIn(self.CHAT, [c["id"] for c in overview["accounts"][0]["chats"]])

    def test_other_conversations_are_untouched(self):
        nova = self.ready()
        db = sqlite3.connect(nova.server.bridge.registry.database("account_1"))
        db.execute("INSERT INTO messages VALUES ('z1', 'other@s.whatsapp.net', 'x', 'keep me', '2026-12-11 09:30:00+08:00', 0)")
        db.commit()
        db.close()
        ask = {"account": "account_1", "chat": self.CHAT}
        nova.call("/api/wa/select", dict(ask, allowed=True))
        nova.call("/api/wa/delete", dict(ask, confirm=True))
        self.assertEqual(self.count(nova, chat="other@s.whatsapp.net"), 1)

    def test_account_2_cannot_be_deleted_from_while_view_only(self):
        nova = self.ready("account_2", 18082)
        ask = {"account": "account_2", "chat": self.CHAT}
        self.assertIn(nova.call("/api/wa/delete", dict(ask, confirm=True))[0], (403, 404))
        self.assertEqual(self.count(nova, "account_2"), 1)  # still there

    def test_demo_conversation_can_be_cleared_too(self):
        nova = self.nova()
        chats = nova.call("/api/wa", method="GET")[1]["accounts"][0]["chats"]
        chat, account = chats[0]["id"], nova.call("/api/wa", method="GET")[1]["accounts"][0]["id"]
        ask = {"account": account, "chat": chat}
        nova.call("/api/wa/select", dict(ask, allowed=True))
        status, data = nova.call("/api/wa/delete", dict(ask, confirm=True))
        self.assertEqual(status, 200)
        self.assertGreater(data["deleted"], 0)


class SettingsWhatsAppTest(AccountsTest):
    def test_settings_tell_the_truth_about_whatsapp(self):
        nova = self.nova()
        self.assertEqual(nova.call("/api/settings", method="GET")[1]["whatsapp"],
                         {"demo": True, "customer": False, "accounts": 0, "view_only": 0})
        nova.call("/api/wa/bridgeadd", dict(slot="account_1", port=18081, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 1"))
        nova.call("/api/wa/bridgeadd", dict(slot="account_2", port=18082, risk_ack=True, passcode=PASS,
                                            confirm="PAIR ACCOUNT 2"))
        self.assertEqual(nova.call("/api/settings", method="GET")[1]["whatsapp"],
                         {"demo": False, "customer": False, "accounts": 1, "view_only": 1})
        nova.call("/api/wa/bridgeaccess", {"slot": "account_2", "allow": True, "risk_ack": True, "passcode": PASS,
                                           "confirm": "READ AND REPLY ON ACCOUNT 2"})
        self.assertEqual(nova.call("/api/settings", method="GET")[1]["whatsapp"]["accounts"], 2)
        self.assertTrue(self.nova(customer=True).call("/api/settings", method="GET")[1]["whatsapp"]["customer"])


class ProofTest(ModesAndNotifierTest):
    def states(self, nova):
        d = nova.call("/api/dashboard", method="GET")[1]
        return {c["text"]: c["state"] for c in d["capabilities"]}

    def test_features_turn_working_only_after_they_really_happened(self):
        nova = self.nova()
        key_n = "Notifications for new WhatsApp messages (Off, Private or Full)"
        key_r = "Quick Reply: draft, edit and confirm in NOVA"
        self.assertEqual((self.states(nova)[key_n], self.states(nova)[key_r]), ("partial", "partial"))
        stub = self.Stub()
        nova.server.wa.connector = stub
        nova.server.notifier.notify = lambda *args: None
        nova.call("/api/wa/notifyset", {"mode": "private"})
        with mock.patch.object(nova.server.wa, "_load", return_value={"selected": {"c1": []}}):
            nova.server.notifier.poll(b"k")  # first look only
            self.assertEqual(self.states(nova)[key_n], "partial")
            stub.rows.append({"id": "m2", "sender": "Sam", "mine": False, "time": "t", "text": "hi"})
            nova.server.notifier.poll(b"k")
        self.assertEqual(self.states(nova)[key_n], "working")
        self.assertEqual(self.states(nova)[key_r], "partial")
        nova.server.wa.proof("reply")  # what a real confirmed send reports
        self.assertEqual(self.states(nova)[key_r], "working")


class ChatGPTKeyTest(AccountsTest):
    KEY = "sk-" + "a" * 30

    def test_key_saved_encrypted_never_shown_and_reply_comes_back(self):
        nova = self.nova()
        self.assertEqual(nova.call("/api/chatgpt", method="GET")[1]["has_key"], False)
        self.assertEqual(nova.call("/api/chatgpt", {"message": "hi"})[0], 409)  # no key yet
        self.assertEqual(nova.call("/api/accounts/openaikey", {"key": "nope", "passcode": PASS})[0], 400)
        self.assertEqual(nova.call("/api/accounts/openaikey", {"key": self.KEY, "passcode": "wrong"})[0], 403)
        status, data = nova.call("/api/accounts/openaikey", {"key": self.KEY, "model": "gpt-4o-mini", "passcode": PASS})
        self.assertEqual((status, data["openai"]), (200, {"has_key": True, "model": "gpt-6-luna"}))  # a retired model moves on
        self.assertNotIn(self.KEY, json.dumps(data))
        raw = (nova.server.store.directory / "openai.key").read_bytes()
        self.assertNotIn(self.KEY.encode(), raw)  # encrypted at rest
        seen = {}
        class Reply:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n): return self.body
        def fake(request, timeout=0):
            seen["url"], seen["auth"] = request.full_url, request.get_header("Authorization")
            seen["body"] = json.loads(request.data)
            return Reply(json.dumps({"choices": [{"message": {"content": "Hello from the cloud"}}]}).encode())
        with mock.patch.object(cloudai._opener, "open", side_effect=fake):
            status, data = nova.call("/api/chatgpt", {"message": "hi there"})
        self.assertEqual((status, data["reply"]), (200, "Hello from the cloud"))
        self.assertEqual(seen["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(seen["body"]["messages"], [{"role": "user", "content": "hi there"}])  # only what you typed
        self.assertEqual((seen["body"]["model"], seen["body"]["reasoning_effort"]), ("gpt-6-luna", "none"))
        nova.call("/api/accounts/openaikey", {"key": self.KEY, "model": "my-model", "passcode": PASS})
        with mock.patch.object(cloudai._opener, "open", side_effect=fake):
            nova.call("/api/chatgpt", {"message": "hi"})
        self.assertEqual(seen["body"]["model"], "my-model")  # your own choice is left alone
        self.assertNotIn("reasoning_effort", seen["body"])
        self.assertEqual(nova.call("/api/accounts/openaikeyremove", {})[1]["openai"]["has_key"], False)

    def test_customer_edition_has_no_chatgpt(self):
        nova = self.nova(customer=True)
        self.assertEqual(nova.call("/api/chatgpt", {"message": "hi"})[0], 403)
        self.assertEqual(nova.call("/api/accounts/openaikey", {"key": self.KEY, "passcode": PASS})[0], 403)


from datetime import timedelta
from nova.calendars import now_sg
TOMORROW = (now_sg() + timedelta(days=1)).strftime("%Y-%m-%d")
FAR = (now_sg() + timedelta(days=60)).strftime("%Y-%m-%d")


class GoogleTasksTest(AccountsTest):
    CLIENT = "1234567890-abcdefg.apps.googleusercontent.com"

    def _fake(self, seen):
        class Reply:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n): return self.body
        def fake(request, timeout=0):
            url = request.full_url
            seen.append((url, request.get_header("Authorization")))
            if url.startswith(gtasks.TOKEN_URL):
                fields = dict(x.split("=") for x in request.data.decode().split("&"))
                if fields["grant_type"] == "authorization_code":
                    return Reply(json.dumps({"refresh_token": "RT-secret-1", "access_token": "A1"}).encode())
                return Reply(json.dumps({"access_token": "A2"}).encode())
            if url.endswith("/users/@me/lists?maxResults=100"):
                return Reply(json.dumps({"items": [{"id": "L1", "title": "Home"}]}).encode())
            return Reply(json.dumps({"items": [
                {"id": "t1", "title": "Renew passport", "due": TOMORROW + "T00:00:00.000Z", "status": "needsAction"},
                {"id": "t2", "title": "Done thing", "due": TOMORROW + "T00:00:00.000Z", "status": "completed"},
                {"id": "t3", "title": "Far away", "due": FAR + "T00:00:00.000Z"},
                {"id": "t4", "title": "No date"}]}).encode())
        return fake

    def test_sign_in_flow_reads_open_tasks_only_and_stores_secrets_encrypted(self):
        nova = self.nova()
        self.assertEqual(nova.call("/api/gtasks/tasks", method="GET")[0], 409)  # not connected
        self.assertEqual(nova.call("/api/gtasks/start", {})[0], 409)  # no client yet
        self.assertEqual(nova.call("/api/accounts/gtasksclient", {"client_id": "x", "client_secret": "y", "passcode": PASS})[0], 400)
        self.assertEqual(nova.call("/api/accounts/gtasksclient", {"client_id": self.CLIENT, "client_secret": "sekret-value", "passcode": "wrong"})[0], 403)
        status, data = nova.call("/api/accounts/gtasksclient", {"client_id": self.CLIENT, "client_secret": "sekret-value", "passcode": PASS})
        self.assertEqual((status, data["gtasks"]), (200, {"has_client": True, "connected": False, "can_change": False}))
        raw = (nova.server.store.directory / "gtasks.json").read_bytes()
        self.assertNotIn(b"sekret-value", raw)
        url = nova.call("/api/gtasks/start", {})[1]["url"]
        self.assertIn("scope=https%3A%2F%2Fwww.googleapis.com%2Fauth%2Ftasks.readonly", url)  # read-only, nothing wider
        state = url.split("state=")[1].split("&")[0]
        seen = []
        with mock.patch.object(gtasks._opener, "open", side_effect=self._fake(seen)):
            self.assertIn("expired", gtasks_callback(nova, "bogus", "code"))  # unknown state is refused
            self.assertIn("connected", gtasks_callback(nova, state, "code"))
            self.assertIn("expired", gtasks_callback(nova, state, "code"))  # one use only
            self.assertTrue(nova.call("/api/accounts/status", {})[1]["gtasks"]["connected"])
            self.assertNotIn(b"RT-secret-1", (nova.server.store.directory / "gtasks.json").read_bytes())
            status, data = nova.call("/api/gtasks/tasks", method="GET")
        self.assertEqual(status, 200)
        titles = {t["title"]: t["due"] for t in data["tasks"]}
        self.assertEqual(titles.get("Renew passport"), TOMORROW)
        self.assertNotIn("Done thing", titles)  # completed
        self.assertNotIn("Far away", titles)  # outside 14 days
        self.assertIn("No date", titles)
        self.assertTrue(all(u.startswith(("https://oauth2.googleapis.com/", "https://tasks.googleapis.com/")) for u, _ in seen))
        self.assertTrue(all(auth is None or auth.startswith("Bearer ") for _, auth in seen))
        self.assertEqual(nova.call("/api/accounts/gtasksremove", {})[1]["gtasks"], {"has_client": False, "connected": False, "can_change": False})

    def test_editing_is_off_until_turned_on_then_changes_need_confirmation(self):
        nova = self.nova()
        nova.call("/api/accounts/gtasksclient", {"client_id": self.CLIENT, "client_secret": "sekret-value", "passcode": PASS})
        seen = []
        base = self._fake(seen)
        calls = []
        def fake(request, timeout=0):
            if request.get_method() in ("PATCH", "DELETE"):
                calls.append((request.get_method(), request.full_url, request.data and json.loads(request.data)))
                class R:
                    def __enter__(s): return s
                    def __exit__(s, *a): return False
                    def read(s, n): return b""
                return R()
            return base(request, timeout)
        def sign_in(write):
            url = nova.call("/api/gtasks/start", {"write": write})[1]["url"]
            self.assertIn("auth%2Ftasks" + ("" if write else ".readonly"), url)
            return url.split("state=")[1].split("&")[0]
        change = {"list_id": "L1", "id": "t1", "title": "New title", "due": "2026-12-20", "notes": "n"}
        with mock.patch.object(gtasks._opener, "open", side_effect=fake):
            gtasks_callback(nova, sign_in(False), "code")
            self.assertEqual(nova.call("/api/gtasks/tasks", method="GET")[1]["can_change"], False)
            self.assertEqual(nova.call("/api/gtasks/update", dict(change, confirmed=True))[0], 403)  # editing is off
            self.assertEqual(nova.call("/api/gtasks/delete", {"list_id": "L1", "id": "t1", "confirmed": True})[0], 403)
            # Google must really grant the wider scope, or editing stays off.
            gtasks_callback(nova, sign_in(True), "code")
            self.assertFalse(nova.call("/api/accounts/status", {})[1]["gtasks"]["can_change"])
            base2 = base
            def granted(request, timeout=0):
                if request.full_url.startswith(gtasks.TOKEN_URL) and b"authorization_code" in request.data:
                    class R:
                        def __enter__(s): return s
                        def __exit__(s, *a): return False
                        def read(s, n): return json.dumps({"refresh_token": "RT2", "scope": gtasks.SCOPE_WRITE}).encode()
                    return R()
                return fake(request, timeout)
            with mock.patch.object(gtasks._opener, "open", side_effect=granted):
                gtasks_callback(nova, sign_in(True), "code")
                self.assertTrue(nova.call("/api/accounts/status", {})[1]["gtasks"]["can_change"])
                self.assertEqual(nova.call("/api/gtasks/update", change)[0], 400)  # not confirmed
                self.assertEqual(nova.call("/api/gtasks/update", dict(change, confirmed=True, due="soon"))[0], 400)
                self.assertEqual(nova.call("/api/gtasks/update", dict(change, confirmed=True, id="../x"))[0], 400)
                self.assertEqual(nova.call("/api/gtasks/update", dict(change, confirmed=True))[0], 200)
                self.assertEqual(nova.call("/api/gtasks/delete", {"list_id": "L1", "id": "t1", "confirmed": True})[0], 200)
                self.assertEqual(nova.call("/api/accounts/gtasksreadonly", {})[1]["gtasks"]["can_change"], False)
                self.assertEqual(nova.call("/api/gtasks/delete", {"list_id": "L1", "id": "t1", "confirmed": True})[0], 403)
        self.assertEqual(calls[0][0], "PATCH")
        self.assertTrue(calls[0][1].startswith("https://tasks.googleapis.com/tasks/v1/lists/L1/tasks/t1"))
        self.assertEqual(calls[0][2], {"title": "New title", "notes": "n", "due": "2026-12-20T00:00:00.000Z"})
        self.assertEqual(calls[1][0], "DELETE")
        self.assertEqual(len(calls), 2)

    def test_customer_edition_has_no_google_tasks(self):
        nova = self.nova(customer=True)
        self.assertEqual(nova.call("/api/gtasks/tasks", method="GET")[0], 403)
        self.assertEqual(nova.call("/api/gtasks/start", {})[0], 403)
        self.assertEqual(nova.call("/api/accounts/gtasksclient", {"client_id": self.CLIENT, "client_secret": "sekret-value", "passcode": PASS})[0], 403)


class CustomerHasNoBrainTest(AccountsTest):
    def test_customer_edition_has_no_ai_brain(self):
        nova = self.nova(customer=True)
        for path in ("/api/brain/status", "/api/brain/search", "/api/brain/folders", "/api/brain/workspaces"):
            self.assertEqual(nova.call(path, {"workspace": "personal"})[0], 403, path)
        self.assertEqual(nova.call("/api/brain", method="GET")[0], 403)
        self.assertTrue(nova.call("/api/settings", method="GET")[1]["customer"])
        services = [x["id"] for x in nova.call("/api/health", method="GET")[1]["services"]]
        self.assertNotIn("brain", services)
        modes = [m["name"] for m in nova.call("/api/dashboard", method="GET")[1]["modes"]]
        self.assertNotIn("AI Brain", modes)

    def test_personal_edition_keeps_the_ai_brain(self):
        nova = self.nova()
        self.assertEqual(nova.call("/api/brain/status", {"workspace": "personal"})[0], 200)
        self.assertFalse(nova.call("/api/settings", method="GET")[1]["customer"])


def gtasks_callback(nova, state, code):
    """Google sends you back with a plain GET and no NOVA session cookie."""
    import urllib.request
    port = nova.server.server_address[1]
    with urllib.request.urlopen("http://127.0.0.1:%d/api/gtasks/callback?state=%s&code=%s" % (port, state, code)) as r:
        return r.read().decode()


class ComposeTest(AccountsTest):
    def test_typed_reply_is_a_draft_that_still_needs_the_normal_approval_to_send(self):
        nova = self.nova()
        ov = nova.call("/api/wa", method="GET")[1]["accounts"][0]
        ask = {"account": ov["id"], "chat": ov["chats"][0]["id"]}
        self.assertEqual(nova.call("/api/wa/compose", dict(ask, text="Yes, 7pm"))[0], 403)  # chat not ticked
        nova.call("/api/wa/select", dict(ask, allowed=True))
        self.assertEqual(nova.call("/api/wa/compose", dict(ask, text="  "))[0], 400)
        status, draft = nova.call("/api/wa/compose", dict(ask, text="  Yes, 7pm  "))
        self.assertEqual((status, draft["text"], draft["by_owner"], draft["status"]), (200, "Yes, 7pm", True, "draft"))
        target = dict(ask, draft=draft["id"])
        self.assertEqual(nova.call("/api/wa/send", dict(target, text="Yes, 7pm", approval="forged"))[0], 403)
        preview = nova.call("/api/wa/approve", dict(target, text="Yes, 7pm"))[1]
        status, sent = nova.call("/api/wa/send", dict(target, text=preview["text"], approval=preview["approval"]))
        self.assertEqual((status, sent["status"]), (200, "sent"))


class SelectManyTest(AccountsTest):
    def test_tick_and_untick_many(self):
        nova = self.nova()
        ov = nova.call("/api/wa", method="GET")[1]["accounts"][0]
        ids = [c["id"] for c in ov["chats"]]
        base = {"account": ov["id"]}
        self.assertEqual(nova.call("/api/wa/selectmany", dict(base, chats=["nope"], allowed=True))[0] // 100, 4)
        self.assertEqual(nova.call("/api/wa/selectmany", dict(base, chats="all", allowed=True))[0], 400)
        self.assertEqual(nova.call("/api/wa/selectmany", dict(base, chats=ids, allowed=True))[1]["changed"], len(ids))
        ticked = lambda: [c["selected"] for c in nova.call("/api/wa", method="GET")[1]["accounts"][0]["chats"]]
        self.assertTrue(all(ticked()))
        nova.call("/api/wa/selectmany", dict(base, chats=ids, allowed=False))
        self.assertFalse(any(ticked()))
