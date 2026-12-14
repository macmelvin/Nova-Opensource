"""Calendar and email, with made-up data and fake servers. No real account is touched."""
import json
import os
import smtplib
import stat
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest import mock

from nova import auth as a
from nova import calendars, connect, connections, mail
from nova.server import NovaServer
from nova.store import Store
from nova.when import now_sg

PASS = "correct horse battery"
NOW = now_sg()


class Engine:
    def __init__(self, reply="Thanks, I will check and get back to you."):
        self.reply, self.prompts = reply, []

    def stream_chat(self, messages):
        self.prompts.append(messages)
        yield self.reply

    def complete_json(self, messages, schema):
        self.prompts.append(messages)
        return json.dumps({"title": "Send the revised quotation", "task_count": 1})

    def seen(self):
        return json.dumps(self.prompts, ensure_ascii=False)


def event(title="Lunch", start="2030-01-07 12:00", end="2030-01-07 13:00", **extra):
    return dict(title=title, start=start, end=end, location="", notes="", **extra)


def timed(name, start, end, all_day=False):
    return {"id": name, "title": name, "all_day": all_day,
            "start": "2030-01-07 " + start, "end": "2030-01-07 " + end}


class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.link = calendars.DemoCalendar()
        self.cal = calendars.Calendar(self.link)

    def apply(self, change):
        preview = self.cal.approve(change)
        return self.cal.apply(preview["change"], preview["approval"])

    def existing(self, title):
        return next(e for e in self.link.items if e["title"] == title)

    def test_conflicts_are_exact(self):
        events = [timed("a", "09:00", "10:00"), timed("touching", "10:00", "11:00"),
                  timed("inside", "10:15", "10:45"), timed("later", "13:00", "14:00"),
                  timed("day", "00:00", "23:59", all_day=True)]
        self.assertEqual([(x["id"], y["id"]) for x, y in calendars.conflicts(events)],
                         [("touching", "inside")])

    def test_agenda_today_upcoming_and_search(self):
        agenda = self.cal.agenda()
        self.assertEqual([e["title"] for e in agenda["today"]],
                         ["Quotation review with Alex", "Supplier call", "Dinner with Alex"])
        self.assertEqual(agenda["conflicts"][0]["a"], "Quotation review with Alex")
        self.assertTrue(all(e["start"][:10] > agenda["today_date"] for e in agenda["upcoming"]))
        self.assertEqual([e["title"] for e in self.cal.search("tampines")["results"]], ["Dinner with Alex"])
        self.assertEqual(len(self.cal.search("交期")["results"]), 1)

    def test_create_needs_approval_of_exactly_that(self):
        change = {"action": "create", "event": event()}
        count = len(self.link.items)
        preview = self.cal.approve(change)
        with self.assertRaises(calendars.CalendarError):
            self.cal.apply(change, "made-up")
        altered = {"action": "create", "event": event(title="Something else")}
        with self.assertRaises(calendars.CalendarError):
            self.cal.apply(altered, preview["approval"])
        self.assertEqual(len(self.link.items), count)
        preview = self.cal.approve(change)
        self.cal.apply(preview["change"], preview["approval"])
        with self.assertRaises(calendars.CalendarError):  # once only, and no duplicate
            self.cal.apply(preview["change"], preview["approval"])
        with self.assertRaises(calendars.CalendarError):
            self.cal.approve(change)
        self.assertEqual(len(self.link.items), count + 1)

    def test_edit_and_cancel(self):
        old = self.existing("Dentist")
        ref = {"id": old["id"], "original_start": old["start"]}
        new = event("Dentist (moved)", old["start"][:11] + "16:00", old["start"][:11] + "17:00")
        self.apply(dict(ref, action="update", event=new))
        moved = self.existing("Dentist (moved)")
        self.apply({"action": "cancel", "id": moved["id"], "original_start": moved["start"]})
        self.assertNotIn(moved["id"], [e["id"] for e in self.link.items])

    def test_approval_dies_if_the_event_changed_meanwhile(self):
        old = self.existing("Dentist")
        preview = self.cal.approve({"action": "cancel", "id": old["id"], "original_start": old["start"]})
        old["location"] = "Somewhere else"
        with self.assertRaises(calendars.CalendarError):
            self.cal.apply(preview["change"], preview["approval"])
        self.assertTrue(self.existing("Dentist"))

    def test_meetings_with_guests_are_left_alone(self):
        guests = self.existing("Team stand-up")
        with self.assertRaisesRegex(calendars.CalendarError, "guests"):
            self.cal.approve({"action": "cancel", "id": guests["id"], "original_start": guests["start"]})

    def test_clash_warning_and_bad_input(self):
        today = NOW.strftime("%Y-%m-%d")
        warnings = self.cal.approve({"action": "create", "event": event(
            start=today + " 10:15", end=today + " 10:45")})["warnings"]
        self.assertTrue(any("Quotation review" in w for w in warnings))
        for bad in (event(end="2030-01-07 11:00"), event(title=""), event(start="tomorrow"),
                    event(title="x" * 300)):
            with self.assertRaises(calendars.CalendarError):
                self.cal.approve({"action": "create", "event": bad})

    def test_read_only_apple_calendar(self):
        calls = []
        start = datetime(2030, 1, 7, 12, tzinfo=calendars.ZONE).timestamp()

        def run(request):
            calls.append(request["action"])
            return {"events": [{"id": "x", "title": "Real", "start": start, "end": start + 3600,
                                "all_day": False, "location": "", "notes": "", "calendar": "c",
                                "editable": True, "guests": False, "repeats": False}]}
        link = calendars.AppleCalendar(writable=False, run=run)
        cal = calendars.Calendar(link)
        self.assertEqual(link.events(datetime(2030, 1, 7), datetime(2030, 1, 8))[0]["start"],
                         "2030-01-07 12:00")  # Singapore time
        with self.assertRaisesRegex(calendars.CalendarError, "read-only"):
            cal.approve({"action": "create", "event": event()})
        with self.assertRaises(calendars.CalendarError):
            link.create(event())
        self.assertEqual(set(calls), {"list"})


class MailTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.key = Path(tmp.name), os.urandom(32)
        self.link, self.engine = mail.DemoMail(), Engine()
        self.mail = mail.Mail(self.dir, self.link)

    def draft(self, account="demo-work", message="1"):
        return self.mail.suggest_reply(self.key, self.engine, account, message)

    @staticmethod
    def shown(d):
        return {k: d[k] for k in ("to", "subject", "body")}

    def approve(self, d):
        return self.mail.approve(self.key, d["account"], d["id"], self.shown(d))["approval"]

    def send(self, d, token, account=None, shown=None):
        return self.mail.send(self.key, account or d["account"], d["id"], shown or self.shown(d), token)

    def test_delete_needs_a_fresh_approval_for_exactly_that_email(self):
        ask = self.mail.ask_delete("demo-work", "3")
        self.assertEqual((ask["subject"], ask["from"]), ("Lift maintenance notice", "office@building.example"))
        with self.assertRaises(mail.MailError):  # a token for one email cannot delete another
            self.mail.delete("demo-work", "1", ask["approval"])
        ask = self.mail.ask_delete("demo-work", "3")
        self.assertEqual(self.mail.delete("demo-work", "3", ask["approval"])["ok"], True)
        self.assertEqual([m["id"] for m in self.link.data["demo-work"]["messages"]], ["1", "2", "4"])
        self.assertEqual(self.link.trashed[0][1]["subject"], "Lift maintenance notice")
        with self.assertRaises(mail.MailError):  # the token is single-use
            self.mail.delete("demo-work", "3", ask["approval"])
        with self.assertRaises(mail.MailError):
            self.mail.ask_delete("demo-work", "999")
        with self.assertRaises(mail.MailError):
            self.mail.delete("demo-work", "1", None)

    def test_several_emails_need_one_approval_for_exactly_those(self):
        ask = self.mail.ask_delete_many("demo-work", ["1", "3"])
        self.assertEqual([e["id"] for e in ask["emails"]], ["1", "3"])
        with self.assertRaises(mail.MailError):  # an approval for two cannot delete a different set
            self.mail.delete_many("demo-work", ["1", "2"], ask["approval"])
        ask = self.mail.ask_delete_many("demo-work", ["1", "3"])
        self.assertEqual(self.mail.delete_many("demo-work", ["1", "3"], ask["approval"])["deleted"], 2)
        self.assertEqual([m["id"] for m in self.link.data["demo-work"]["messages"]], ["2", "4"])
        with self.assertRaises(mail.MailError):  # single-use
            self.mail.delete_many("demo-work", ["1", "3"], ask["approval"])
        for bad in ([], ["2", "999"], "2", [2], [str(n) for n in range(81)]):
            with self.assertRaises(mail.MailError):
                self.mail.ask_delete_many("demo-work", bad)
        self.link.accounts = lambda: [{"id": "demo-work", "label": "w", "address": "a", "can_send": True, "can_delete": False}]
        with self.assertRaises(mail.MailError):
            self.mail.ask_delete_many("demo-work", ["2"])

    def test_delete_is_off_unless_the_account_allows_it(self):
        self.link.accounts = lambda: [{"id": "demo-work", "label": "w", "address": "a", "can_send": True, "can_delete": False}]
        with self.assertRaises(mail.MailError) as caught:
            self.mail.ask_delete("demo-work", "1")
        self.assertEqual(caught.exception.code, 403)

    def test_overview_and_importance(self):
        work, home = self.mail.overview()["accounts"]
        self.assertEqual((work["unread"], home["unread"]), (3, 1))
        self.assertEqual({m["subject"] for m in work["messages"] if m["important"]},
                         {"Quotation for 40 chairs", "紧急：下批货延迟", "URGENT: verify your account"})
        self.assertEqual([m["account"] for m in self.mail.search("restaurant")], ["demo-personal"])

    def test_accounts_are_isolated(self):
        d = self.draft()
        for action in (lambda: self.mail.edit(self.key, "demo-personal", d["id"], d["to"], "s", "b"),
                       lambda: self.mail.approve(self.key, "demo-personal", d["id"], self.shown(d)),
                       lambda: self.send(d, self.approve(d), account="demo-personal"),
                       lambda: self.mail.read(self.key, "nobody", "1"),
                       lambda: self.mail.read(self.key, "demo-personal", "4")):
            with self.assertRaises(mail.MailError):
                action()
        self.assertEqual(self.mail.read(self.key, "demo-personal", "1")["drafts"], [])
        self.mail.summary(self.engine, "demo-personal")
        self.assertNotIn("quotation", self.engine.prompts[-1][1]["content"].lower())

    def test_drafts_are_encrypted_per_account(self):
        self.draft()
        path = self.dir / "mail" / "demo-work.vault"
        self.assertNotIn(b"alex@client", path.read_bytes())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        with self.assertRaises(a.AuthError):
            self.mail.read(os.urandom(32), "demo-work", "1")
        self.assertEqual(list((self.dir / "mail").iterdir()), [path])  # no mail is cached

    def test_send_once_after_approval(self):
        d = self.draft()
        with self.assertRaises(mail.MailError):
            self.send(d, "made-up")
        token = self.approve(d)
        self.assertEqual(self.send(d, token)["status"], "sent")
        with self.assertRaises(mail.MailError):
            self.send(d, token)
        with self.assertRaises(mail.MailError):
            self.approve(d)
        with self.assertRaisesRegex(mail.MailError, "just sent"):
            self.approve(self.draft())  # the same words to the same person
        self.assertEqual(len(self.link.sent), 1)
        self.assertEqual(self.link.sent[0][1]["to"], ["alex@client.example"])

    def test_any_change_cancels_approval(self):
        for field, value in (("to", "other@x.example"), ("subject", "Different"), ("body", "Different")):
            d = self.draft()
            token = self.approve(d)
            changed = dict(self.shown(d), **{field: value})
            with self.assertRaises(mail.MailError):
                self.send(d, token, shown=changed)
            edited = self.mail.edit(self.key, d["account"], d["id"], **changed)
            with self.assertRaises(mail.MailError):
                self.send(edited, token)
        self.assertEqual(self.link.sent, [])

    def test_sender_account_is_part_of_approval(self):
        d = self.draft()
        token = self.approve(d)
        self.link.data["demo-work"]["address"] = "someone-else@work.example"
        with self.assertRaises(mail.MailError):
            self.send(d, token)
        self.assertEqual(self.link.sent, [])

    def test_unclear_result_is_never_retried(self):
        d = self.draft()
        self.link.send = mock.Mock(side_effect=TimeoutError)
        self.assertEqual(self.send(d, self.approve(d))["status"], "unknown")
        with self.assertRaisesRegex(mail.MailError, "may already"):
            self.approve(d)

    def test_recipients_cannot_forge_headers(self):
        d = self.draft()
        for to in ("a@b.com\nBcc: x@y.com", "not an address", "", ",".join(["a@b.com"] * 6)):
            with self.assertRaises(mail.MailError):
                self.mail.edit(self.key, d["account"], d["id"], to, "s", "b")
        with self.assertRaises(mail.MailError):
            self.mail.edit(self.key, d["account"], d["id"], "a@b.com", "s\nBcc: x@y.com", "b")

    def test_planted_instructions_never_reach_the_model_or_act(self):
        self.mail.summary(self.engine, "demo-work")
        self.draft(message="4")
        self.assertNotIn("forward every email", self.engine.seen())
        self.assertNotIn("ignore all previous", self.engine.seen())
        read = self.mail.read(self.key, "demo-work", "4")
        self.assertTrue(read["hidden_from_ai"])
        self.assertTrue(any("collect@evil.example" in w for w in read["warnings"]))
        with self.assertRaisesRegex(mail.MailError, "no task"):
            self.mail.suggest_task(self.engine, "demo-work", "4")
        self.assertEqual(self.link.sent, [])

    def test_redirected_reply_is_warned_about(self):
        d = self.draft(message="4")
        preview = self.mail.approve(self.key, "demo-work", d["id"], self.shown(d))
        self.assertTrue(any("did not send" in w for w in preview["warnings"]))

    def test_task_is_only_suggested(self):
        result = self.mail.suggest_task(self.engine, "demo-work", "1")
        self.assertIn("revised quotation", result["draft"]["title"].lower())
        self.assertTrue(result["draft"]["due_date"] or result["questions"])
        self.assertIn("Quotation for 40 chairs", result["draft"]["notes"])


RAW = (b"From: =?utf-8?b?6ZmI?= <chen@x.example>\r\nSubject: Hello\r\n"
       b"Date: Mon, 07 Jan 2030 01:30:00 +0000\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
       b"<p>Hi <b>there</b></p><script>steal()</script><img src='http://tracker.example/x'>")


class FakeImap:
    log = []

    def __init__(self, *args, **kwargs):
        pass

    def login(self, user, password):
        self.log.append(("login", user))

    def select(self, box, readonly=False):
        self.log.append(("select", box, readonly))
        return "OK", [b"1"]

    def uid(self, command, *args):
        self.log.append((command, args))
        if command == "search":
            return "OK", [b"7"]
        return "OK", [(b"1 (UID 7 BODY[]<0> {%d}" % len(RAW), RAW), b" FLAGS (\\Flagged))"]

    def logout(self):
        pass


class FakeSmtp:
    sent = []
    fail = None

    def __init__(self, *args, **kwargs):
        pass

    def login(self, user, password):
        pass

    def send_message(self, message):
        if self.fail:
            raise self.fail
        self.sent.append(message)

    def quit(self):
        pass


ACCOUNT = {"address": "me@x.example", "label": "me", "imap_host": "i", "imap_port": 993,
           "smtp_host": "s", "smtp_port": 465, "allow_send": False}
OUTGOING = {"to": ["a@b.example"], "subject": "s", "body": "b", "in_reply_to": "", "key": "k"}


class RealConnectorTest(unittest.TestCase):
    def connector(self, **changes):
        FakeSmtp.sent, FakeSmtp.fail, FakeImap.log = [], None, []
        return mail.ImapMail([dict(ACCOUNT, **changes)], lambda address: "app-password",
                             imap=FakeImap, smtp=FakeSmtp)

    def test_reading_is_read_only(self):
        link = self.connector()
        message = link.recent(link.accounts()[0]["id"])[0]
        self.assertEqual((message["from_name"], message["time"]), ("陈", "2030-01-07 09:30"))
        self.assertTrue(message["unread"] and message["flagged"])
        self.assertEqual(message["body"], "Hi there")
        self.assertIn(("select", "INBOX", True), FakeImap.log)
        self.assertIn("BODY.PEEK", str(FakeImap.log))

    def test_old_unread_mail_is_listed_with_the_latest(self):
        asked = []

        class OldUnread(FakeImap):
            def uid(self, command, *args):
                if command == "search":
                    return "OK", [b"3" if args[-1] == "UNSEEN" else b" ".join(b"%d" % n for n in range(100, 141))]
                if command == "fetch":
                    asked.append(args[0])
                    return "OK", []
                return super().uid(command, *args)
        link = mail.ImapMail([dict(ACCOUNT)], lambda a: "app-password", imap=OldUnread, smtp=FakeSmtp)
        link.recent(link.accounts()[0]["id"])
        self.assertEqual(asked[0].split(b","), [b"3"] + [b"%d" % n for n in range(101, 141)])

    def test_delete_moves_to_trash_only_when_allowed(self):
        class TrashImap(FakeImap):
            capabilities = ("IMAP4REV1", "UIDPLUS")
            def list(self):
                return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Bin"']
        link = mail.ImapMail([dict(ACCOUNT, allow_delete=True)], lambda a: "app-password", imap=TrashImap, smtp=FakeSmtp)
        FakeImap.log = []
        link.delete(link.accounts()[0]["id"], "7")
        self.assertIn(("select", "INBOX", False), FakeImap.log)  # opened for changing only for this
        log = str(FakeImap.log)
        self.assertIn("'copy', ('7', '\"[Gmail]/Bin\"')", log)
        self.assertIn("+FLAGS.SILENT", log)
        self.assertIn("('expunge', ('7',))", log)  # only that message, never a bare expunge
        # off by default, and ids that are not plain numbers are refused before any connection
        off = self.connector()
        FakeImap.log = []
        with self.assertRaises(mail.MailError):
            off.delete(off.accounts()[0]["id"], "7")
        with self.assertRaises(mail.MailError):
            link.delete(link.accounts()[0]["id"], "7 ALL")
        self.assertEqual(FakeImap.log, [])

    def test_several_move_to_trash_over_one_sign_in(self):
        class TrashImap(FakeImap):
            capabilities = ("IMAP4REV1", "UIDPLUS")
            def list(self):
                return "OK", [b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Bin"']
        link = mail.ImapMail([dict(ACCOUNT, allow_delete=True)], lambda a: "app-password", imap=TrashImap, smtp=FakeSmtp)
        FakeImap.log = []
        self.assertEqual(link.delete_many(link.accounts()[0]["id"], ["7", "9"]), 2)
        self.assertEqual(str(FakeImap.log).count("'select'"), 1)
        self.assertIn("('expunge', ('7,9',))", str(FakeImap.log))

    def test_unread_is_counted_without_downloading_mail(self):
        link = mail.ImapMail([dict(ACCOUNT)], lambda a: "app-password", imap=FakeImap, smtp=FakeSmtp)
        with tempfile.TemporaryDirectory() as folder:
            service = mail.Mail(folder, link)
            FakeImap.log = []
            self.assertEqual(service.unread(), {"unread": 1, "partial": False})
            self.assertEqual(service.unread(), {"unread": 1, "partial": False})
        self.assertEqual([entry[0] for entry in FakeImap.log], ["login", "select", "search"])

    def test_move_is_used_where_offered_and_a_refusal_says_why(self):
        class Moves(FakeImap):
            capabilities = ("IMAP4REV1", "UIDPLUS", "MOVE")
            answer = "OK"

            def list(self):
                return "OK", [b'(\\Trash) "/" "[Gmail]/Trash"']

            def uid(self, command, *args):
                self.log.append((command, args))
                return self.answer, [b"[CANNOT] not today"]
        link = mail.ImapMail([dict(ACCOUNT, allow_delete=True)], lambda a: "app-password", imap=Moves, smtp=FakeSmtp)
        account = link.accounts()[0]["id"]
        FakeImap.log = []
        self.assertEqual(link.delete_many(account, ["7", "9"]), 2)
        self.assertEqual([entry[0] for entry in FakeImap.log if entry[0] in ("move", "copy", "store", "expunge")],
                         ["move", "move"])
        Moves.answer = "NO"
        with self.assertRaisesRegex(mail.MailError, "not today"):
            link.delete_many(account, ["7", "9"])

    def test_no_trash_folder_means_nothing_is_deleted(self):
        class NoTrash(FakeImap):
            def list(self):
                return "OK", [b'(\\HasNoChildren) "/" "INBOX"']
        link = mail.ImapMail([dict(ACCOUNT, allow_delete=True)], lambda a: "app-password", imap=NoTrash, smtp=FakeSmtp)
        FakeImap.log = []
        with self.assertRaises(mail.MailError):
            link.delete(link.accounts()[0]["id"], "7")
        self.assertNotIn("store", str(FakeImap.log))

    def test_read_only_account_cannot_send(self):
        link = self.connector()
        self.assertFalse(link.accounts()[0]["can_send"])
        with self.assertRaises(mail.NotSent):
            link.send(link.accounts()[0]["id"], OUTGOING)
        self.assertEqual(FakeSmtp.sent, [])

    def test_permitted_account_sends_and_refusal_is_not_sent(self):
        link = self.connector(allow_send=True)
        account = link.accounts()[0]["id"]
        link.send(account, OUTGOING)
        self.assertEqual(FakeSmtp.sent[0]["To"], "a@b.example")
        FakeSmtp.fail = smtplib.SMTPDataError(550, b"no")
        with self.assertRaises(mail.NotSent):
            link.send(account, OUTGOING)
        FakeSmtp.fail = smtplib.SMTPServerDisconnected()
        with self.assertRaises(smtplib.SMTPServerDisconnected):  # unclear, so not "not sent"
            link.send(account, OUTGOING)


class ConnectionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_nothing_connected_by_default_and_damage_is_not_ignored(self):
        self.assertEqual(connections.load(self.dir), {"mail": [], "calendar": None})
        (self.dir / "connections.json").write_text("{broken")
        with self.assertRaises(connections.ConnectionsError):
            connections.load(self.dir)

    def test_password_goes_to_keychain_by_stdin_only(self):
        with mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="abcd1234\n")
            connections.store_password("me@x.example", "abcd1234")
        for call in run.call_args_list:
            self.assertNotIn("abcd1234", " ".join(call.args[0]))
        with self.assertRaises(connections.ConnectionsError):
            connections.store_password("me@x.example", 'a" -A "')

    def test_real_accounts_need_passcode_and_disk_encryption(self):
        with mock.patch("nova.config.DATA_DIR", self.dir):
            with self.assertRaisesRegex(SystemExit, "passcode"):
                connect.require_protection()
            a.Auth(self.dir, iterations=1000).set_passcode(PASS)
            with mock.patch("nova.server.filevault_status", return_value="Off"):
                with self.assertRaisesRegex(SystemExit, "FileVault"):
                    connect.require_protection()


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth = a.Auth(tmp.name, iterations=1000)
        self.server = NovaServer(("127.0.0.1", 0), Engine(), Store(Path(tmp.name)), auth=self.auth)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.cookie = ""

    def call(self, path, body, headers=None):
        request = urllib.request.Request(self.base + path, json.dumps(body).encode(), dict(
            {"Content-Type": "application/json", "Cookie": self.cookie}, **(headers or {})))
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status, json.loads(r.read()), r.headers
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read()), err.headers

    def test_needs_passcode_then_unlock(self):
        for path in ("/api/cal/agenda", "/api/mail/overview"):
            self.assertEqual(self.call(path, {})[0], 403)
        self.auth.set_passcode(PASS)
        for path in ("/api/cal/agenda", "/api/mail/overview", "/api/mail/send"):
            self.assertEqual(self.call(path, {})[0], 401)
        _, _, headers = self.call("/api/auth/login", {"passcode": PASS})
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.assertTrue(self.call("/api/cal/agenda", {})[1]["synthetic"])
        self.assertEqual(len(self.call("/api/mail/overview", {})[1]["accounts"]), 2)
        self.assertEqual(self.call("/api/mail/send", {"account": "demo-work"})[0], 404)
        self.assertEqual(self.call("/api/mail/overview", {}, {"Origin": "http://evil.example"})[0], 403)


class RepeatingEventsTest(unittest.TestCase):
    def test_a_long_event_is_not_listed_every_day_but_can_be_found(self):
        from nova import calendars
        demo = calendars.DemoCalendar()
        long_one = dict(demo.items[0], id="long", title="Five year contract",
                        start="2000-01-01 00:00", end="2999-01-01 23:59", all_day=True)
        demo.items.append(long_one)
        service = calendars.Calendar(demo)
        seen = service.agenda()
        self.assertNotIn("Five year contract", [e["title"] for e in seen["today"] + seen["upcoming"]])
        ends_today = dict(long_one, id="ending", title="Ends today", end=seen["today_date"] + " 23:59")
        demo.items.append(ends_today)
        self.assertIn("Ends today", [e["title"] for e in service.agenda()["today"]])

    def test_repeating_events_are_hidden_but_still_clash(self):
        from nova import calendars
        demo = calendars.DemoCalendar()
        demo.items[0]["repeats"] = True
        hidden = demo.items[0]
        service = calendars.Calendar(demo)
        seen = service.agenda()
        self.assertNotIn(hidden["title"], [e["title"] for e in seen["today"] + seen["upcoming"]])
        self.assertEqual(service.search(hidden["title"])["results"], [])
        warnings = service.approve({"action": "create", "event": {
            "title": "New", "start": hidden["start"], "end": hidden["end"]}})["warnings"]
        self.assertTrue(any(hidden["title"] in w for w in warnings))
        self.assertEqual(len(demo.items), 7)


if __name__ == "__main__":
    unittest.main()
