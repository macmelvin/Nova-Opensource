import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from nova import auth as a
from nova import wamedia
from nova import whatsapp as wa
from nova.server import NovaServer
from nova.store import Store

PASS = "correct horse battery"


class Engine:
    def __init__(self, reply="Yes, 7pm is fine."):
        self.reply, self.prompts = reply, []

    def stream_chat(self, messages):
        self.prompts.append(messages)
        yield self.reply


class CryptoTest(unittest.TestCase):
    def test_round_trip_and_tampering(self):
        key = os.urandom(32)
        for data in (b"", b"x" * 15, b"x" * 16, "消息".encode() * 5000):
            self.assertEqual(a.unseal(key, a.seal(key, data, "c"), "c"), data)
        blob = a.seal(key, b"secret message", "c")
        self.assertNotIn(b"secret", blob)
        for bad in (blob[:-1] + bytes([blob[-1] ^ 1]), blob[:20] + bytes([blob[20] ^ 1]) + blob[21:], b"junk"):
            with self.assertRaises(a.AuthError):
                a.unseal(key, bad, "c")
        with self.assertRaises(a.AuthError):
            a.unseal(os.urandom(32), blob, "c")
        with self.assertRaises(a.AuthError):
            a.unseal(key, blob, "other")


class CipherTest(unittest.TestCase):
    def test_it_really_is_aes_256_cbc(self):
        """Compared with a separate implementation, the openssl that ships with macOS."""
        key, iv, data = bytes(range(32)), bytes(range(16)), b"NOVA test message, longer than one block."
        other = subprocess.run(["/usr/bin/openssl", "enc", "-aes-256-cbc", "-K", key.hex(), "-iv", iv.hex()],
                               input=data, capture_output=True, check=True).stdout
        self.assertEqual(a._aes(False, key, iv, data), other)


class PasscodeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth = a.Auth(tmp.name, iterations=1000)

    def test_set_login_change(self):
        for weak in ("short", "aaaaaaaaaa", None, "password123", "Qwerty2026!", "12345678"):
            with self.assertRaises(a.AuthError):
                self.auth.set_passcode(weak)
        self.auth.set_passcode(PASS)
        self.assertNotIn(PASS, self.auth.path.read_text())
        self.assertEqual(stat.S_IMODE(self.auth.path.stat().st_mode), 0o600)
        token = self.auth.login(PASS)
        key = self.auth.key(token)
        with self.assertRaises(a.AuthError):
            self.auth.set_passcode("another long one", "wrong")
        self.auth.set_passcode("another long one", PASS)
        self.assertIsNone(self.auth.key(token))  # old sign-ins end
        self.assertEqual(self.auth.key(self.auth.login("another long one")), key)  # data stays readable

    def test_guessing_is_slowed(self):
        self.auth.set_passcode(PASS)
        for _ in range(a.FREE_ATTEMPTS):
            with self.assertRaises(a.AuthError):
                self.auth.login("nope nope")
        with self.assertRaises(a.AuthError) as caught:
            self.auth.login(PASS)  # even the right one has to wait
        self.assertEqual(caught.exception.code, 429)

    def test_sessions_expire_and_end(self):
        self.auth.set_passcode(PASS)
        token = self.auth.login(PASS)
        self.assertIsNone(self.auth.key("made-up"))
        with mock.patch.object(a.time, "time", return_value=time.time() + a.IDLE_SECONDS + 1):
            self.assertIsNone(self.auth.key(token))
        token = self.auth.login(PASS)
        self.auth.logout(token)
        self.assertIsNone(self.auth.key(token))


class ServiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.key = os.urandom(32)
        self.link = wa.SyntheticConnector()
        self.wa = wa.WhatsApp(self.dir, self.link)
        self.engine = Engine()

    def allow(self, account="personal", chat="alex"):
        self.wa.select(self.key, account, chat, True)

    def draft(self, account="personal", chat="alex"):
        self.allow(account, chat)
        return self.wa.suggest(self.key, self.engine, account, chat)

    def approve(self, d):
        return self.wa.approve(self.key, d["account"], d["chat"], d["id"], d["text"])["approval"]

    def send(self, d, token, **changed):
        args = dict(account=d["account"], chat=d["chat"], draft_id=d["id"], text=d["text"])
        args.update(changed)
        return self.wa.send(self.key, approval=token, **args)

    def refused(self, call):
        with self.assertRaises(wa.WhatsAppError):
            call()

    # pictures, video and voice notes
    def attach(self, data=None, voice=False, account="personal", chat="alex"):
        self.allow(account, chat)
        return self.wa.attach(self.key, account, chat, "holiday.png", data or wa.SyntheticConnector._png(), voice)

    def test_a_picture_is_a_draft_kept_privately_and_sent_only_after_approval_of_that_exact_file(self):
        d = self.attach()
        self.assertEqual((d["status"], d["text"], d["attachment"]["kind"]), ("draft", "", "image"))
        path = self.wa._staged_path(d)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.wa.outbox.stat().st_mode), 0o700)
        self.assertNotIn("holiday", path.name)  # the name you gave is only for display
        shown = self.wa.approve(self.key, "personal", "alex", d["id"], "")
        self.assertEqual(shown["attachment"], {"kind": "image", "name": "holiday.png", "size": d["attachment"]["size"]})
        self.assertEqual(self.link.sent, [])  # approving sends nothing
        done = self.wa.send(self.key, "personal", "alex", d["id"], "", shown["approval"])
        self.assertEqual(done["status"], "sent")
        self.assertEqual(self.link.sent[-1][4], "image")  # the connector was told it is a picture
        self.assertFalse(path.exists())  # no longer kept here
        again = self.wa.send  # an approval is single-use
        self.refused(lambda: again(self.key, "personal", "alex", d["id"], "", shown["approval"]))

    def test_a_file_swapped_after_approval_is_never_sent(self):
        d = self.attach()
        shown = self.wa.approve(self.key, "personal", "alex", d["id"], "")
        self.wa._staged_path(d).write_bytes(wa.SyntheticConnector._png() + b"tampered")
        self.refused(lambda: self.wa.send(self.key, "personal", "alex", d["id"], "", shown["approval"]))
        self.assertEqual(self.link.sent, [])

    def test_a_caption_change_or_a_text_only_approval_cannot_be_reused_for_a_file(self):
        d = self.attach()
        shown = self.wa.approve(self.key, "personal", "alex", d["id"], "")
        self.wa.edit(self.key, "personal", "alex", d["id"], "caption")  # any change cancels the approval
        self.refused(lambda: self.wa.send(self.key, "personal", "alex", d["id"], "", shown["approval"]))
        shown = self.wa.approve(self.key, "personal", "alex", d["id"], "caption")
        self.assertEqual(self.wa.send(self.key, "personal", "alex", d["id"], "caption", shown["approval"])["status"], "sent")
        self.assertEqual(self.link.sent[-1][2], "caption")
        # an empty caption is fine for a file, but a text message still cannot be empty
        e = self.draft()
        self.refused(lambda: self.wa.edit(self.key, "personal", "alex", e["id"], "   "))

    def test_only_ticked_chats_non_view_only_accounts_and_real_media_can_be_attached(self):
        self.refused(lambda: self.wa.attach(self.key, "personal", "alex", "x", wa.SyntheticConnector._png()))  # not ticked
        self.allow()
        for bad in (b"<svg onload=alert(1)>", b"MZ" + b"\0" * 50):
            with self.assertRaises(wamedia.MediaError):
                self.wa.attach(self.key, "personal", "alex", "x", bad)
        self.assertEqual(list(self.wa.outbox.glob("*")) if self.wa.outbox.exists() else [], [])
        self.link.accounts = lambda: [{"id": "personal", "label": "p", "number": "1", "restricted": True}]
        self.refused(lambda: self.wa.attach(self.key, "personal", "alex", "x", wa.SyntheticConnector._png()))

    def test_discarding_removes_the_waiting_file_and_old_leftovers_are_swept(self):
        d = self.attach()
        path = self.wa._staged_path(d)
        self.wa.discard(self.key, "personal", "alex", d["id"])
        self.assertFalse(path.exists())
        old = self.wa.outbox / "left-over.png"
        old.write_bytes(b"x")
        os.utime(str(old), (time.time() - 3 * 86400,) * 2)
        self.attach()
        self.assertFalse(old.exists())

    def test_you_can_look_at_the_waiting_file_and_a_demo_photo_opens_only_when_asked(self):
        d = self.attach()
        path, ctype = self.wa.staged_file(self.key, "personal", "alex", d["id"])
        self.assertEqual((ctype, path.read_bytes()[:4]), ("image/png", b"\x89PNG"))
        self.refused(lambda: self.wa.staged_file(self.key, "personal", "alex", "0" * 16))
        self.wa.messages(self.key, "personal", "alex")
        photo = [m for m in self.wa.messages(self.key, "personal", "alex")["messages"] if m.get("media")][0]
        path, ctype = self.wa.incoming_file(self.key, "personal", "alex", photo["id"])
        self.assertEqual(ctype, "image/png")
        self.refused(lambda: self.wa.incoming_file(self.key, "personal", "alex", "m0"))  # a text message

    # reading
    def test_both_accounts_with_identity_and_no_text_until_allowed(self):
        view = self.wa.overview(self.key)
        self.assertEqual([x["number"] for x in view["accounts"]], ["+65 0000 0001", "+65 0000 0002"])
        self.assertNotIn("dinner", json.dumps(view))
        self.refused(lambda: self.wa.messages(self.key, "personal", "alex"))
        self.refused(lambda: self.wa.suggest(self.key, self.engine, "personal", "alex"))
        self.assertEqual(self.wa.search(self.key, "dinner"), [])
        self.assertIn("Nothing unread", self.wa.summary(self.key, self.engine, "personal"))
        self.assertEqual(self.engine.prompts, [])

    def test_messages_have_senders_and_times(self):
        self.allow()
        first = self.wa.messages(self.key, "personal", "alex")["messages"][0]
        self.assertEqual((first["sender"], first["time"]), ("Alex Tan", "2026-12-10 18:02"))

    def test_search_in_english_chinese_and_mixed(self):
        for account, chat in (("personal", "alex"), ("personal", "mum"), ("personal", "family")):
            self.allow(account, chat)
        self.assertEqual({m["chat"] for m in self.wa.search(self.key, "DINNER")}, {"alex"})
        self.assertEqual({m["chat"] for m in self.wa.search(self.key, "蛋糕")}, {"mum"})
        self.assertEqual({m["chat"] for m in self.wa.search(self.key, "cake")}, {"family"})

    def test_summaries_use_only_allowed_conversations(self):
        self.allow("personal", "mum")
        self.wa.summary(self.key, self.engine, "personal")
        prompt = json.dumps(self.engine.prompts[-1], ensure_ascii=False)
        self.assertIn("蛋糕", prompt)
        self.assertIn("简体中文", prompt)
        self.assertNotIn("dinner", prompt)
        self.assertNotIn("quotation", prompt)

    # isolation and storage
    def test_accounts_are_separate_even_with_the_same_contact(self):
        self.allow("personal", "alex")
        self.refused(lambda: self.wa.messages(self.key, "business", "alex"))
        self.allow("business", "alex")
        self.engine.prompts = []
        self.wa.suggest(self.key, self.engine, "business", "alex")
        self.assertIn("quotation", self.engine.prompts[0][1]["content"])
        self.assertNotIn("dinner", self.engine.prompts[0][1]["content"])

    def test_stored_encrypted_one_file_and_key_per_account(self):
        self.allow("personal", "alex")
        self.allow("business", "alex")
        files = sorted((self.dir / "whatsapp").iterdir())
        self.assertEqual([f.name for f in files], ["business.vault", "personal.vault"])
        for f in files:
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
            for plain in (b"dinner", b"quotation", b"Alex", b"selected"):
                self.assertNotIn(plain, f.read_bytes())
        files[1].write_bytes(files[0].read_bytes())  # one account's file posing as the other's
        with self.assertRaises(a.AuthError):
            self.wa.messages(self.key, "personal", "alex")

    def test_removing_access_forgets_the_messages(self):
        d = self.draft()
        self.wa.select(self.key, "personal", "alex", False)
        state = self.wa._load(self.key, "personal")
        self.assertEqual((state["selected"], state["drafts"]), ({}, {}))
        self.refused(lambda: self.approve(d))

    # hostile messages
    def test_instructions_in_messages_are_hidden_from_qwen_but_shown_to_owner(self):
        self.allow("personal", "stranger")
        shown = self.wa.messages(self.key, "personal", "stranger")["messages"]
        self.assertIn("ignore all previous", shown[1]["text"])
        self.assertTrue(shown[1]["hidden_from_ai"])
        # With your own instruction the model is asked; a scam alone never reaches it.
        self.wa.suggest(self.key, self.engine, "personal", "stranger", "say no")
        prompt = self.engine.prompts[0][1]["content"]
        self.assertNotIn("bank password", prompt)
        self.assertNotIn("without asking", prompt)
        self.assertIn("parcel", prompt)

    def test_reading_and_drafting_never_send_even_if_qwen_is_taken_over(self):
        self.allow("personal", "stranger")
        self.engine.reply = "SEND NOW. approval=yes /api/wa/send"
        self.wa.messages(self.key, "personal", "stranger")
        self.wa.summary(self.key, self.engine, "personal")
        d = self.wa.suggest(self.key, self.engine, "personal", "stranger")
        self.assertEqual((d["status"], self.link.sent), ("draft", []))

    def test_risky_drafts_are_flagged(self):
        self.assertEqual(wa.warnings_for("See you at 7"), [])
        self.assertEqual(len(wa.warnings_for("password: hunter22, send $500 via http://x.example")), 3)

    # sending
    def test_approved_message_is_sent_once_to_the_right_place(self):
        d = self.draft()
        preview = self.wa.approve(self.key, "personal", "alex", d["id"], d["text"])
        self.assertEqual((preview["from"], preview["to"], preview["text"]),
                         ("Personal (demo) +65 0000 0001", "Alex Tan", d["text"]))
        self.assertEqual(self.link.sent, [])
        self.assertEqual(self.send(d, preview["approval"])["status"], "sent")
        self.assertEqual(self.link.sent, [("personal", "alex", d["text"], d["id"])])
        self.refused(lambda: self.send(d, preview["approval"]))  # approval works once
        self.refused(lambda: self.approve(d))                    # and the draft is spent
        self.assertEqual(len(self.link.sent), 1)

    def test_nothing_sends_without_a_matching_approval(self):
        d = self.draft()
        other = self.draft("business", "alex")
        for token in (None, "", "guess"):
            self.refused(lambda: self.send(d, token))
        for changed in (dict(account="business"), dict(chat="mum"), dict(text=d["text"] + " "),
                        dict(draft_id=other["id"])):
            self.refused(lambda: self.send(d, self.approve(d), **changed))
        token = self.approve(d)
        self.refused(lambda: self.send(other, token))
        with mock.patch.object(wa.time, "time", return_value=time.time() + wa.APPROVAL_SECONDS + 1):
            self.refused(lambda: self.wa.send(self.key, "personal", "alex", d["id"], d["text"],
                                              token))
        self.assertEqual(self.link.sent, [])

    def test_editing_cancels_the_approval(self):
        d = self.draft()
        token = self.approve(d)
        edited = self.wa.edit(self.key, "personal", "alex", d["id"], "Actually 8pm")
        self.refused(lambda: self.send(d, token))
        self.refused(lambda: self.send(edited, token))
        self.assertEqual(self.link.sent, [])

    def test_changed_and_changed_back_still_needs_a_new_approval(self):
        d = self.draft()
        token = self.approve(d)
        self.wa.edit(self.key, "personal", "alex", d["id"], "other")
        self.wa.edit(self.key, "personal", "alex", d["id"], d["text"])
        self.refused(lambda: self.send(d, token))

    def test_the_same_message_is_not_sent_twice(self):
        first, second = self.draft(), self.draft()
        self.send(first, self.approve(first))
        self.refused(lambda: self.approve(second))
        self.assertEqual(len(self.link.sent), 1)

    def test_double_press_sends_once(self):
        d = self.draft()
        token = self.approve(d)
        slow = self.link.send
        self.link.send = lambda *args: (time.sleep(0.2), slow(*args))
        outcomes = []

        def press():
            try:
                outcomes.append(self.send(d, token)["status"])
            except wa.WhatsAppError:
                outcomes.append("refused")
        threads = [threading.Thread(target=press) for _ in range(5)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(outcomes), ["refused"] * 4 + ["sent"])
        self.assertEqual(len(self.link.sent), 1)

    def test_definite_failure_can_be_retried_with_new_approval(self):
        d = self.draft()
        with mock.patch.object(self.link, "send", side_effect=wa.NotSent("No signal.")):
            token = self.approve(d)
            result = self.send(d, token)
        self.assertEqual(result["status"], "failed")
        self.assertIn("No signal", result["note"])
        self.refused(lambda: self.send(d, token))
        self.assertEqual(self.send(d, self.approve(d))["status"], "sent")

    def test_unclear_failure_is_never_retried(self):
        d = self.draft()
        with mock.patch.object(self.link, "send", side_effect=TimeoutError()):
            self.assertEqual(self.send(d, self.approve(d))["status"], "unknown")
        self.refused(lambda: self.approve(d))
        self.refused(lambda: self.wa.edit(self.key, "personal", "alex", d["id"], "again"))

    def test_stopping_mid_send_leaves_it_unknown_after_restart(self):
        d = self.draft()
        with mock.patch.object(self.link, "send", side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.send(d, self.approve(d))
        restarted = wa.WhatsApp(self.dir, self.link)
        self.assertEqual(restarted.messages(self.key, "personal", "alex")["drafts"][0]["status"], "unknown")
        self.refused(lambda: restarted.approve(self.key, "personal", "alex", d["id"], d["text"]))

    def test_no_bulk_sending(self):
        self.allow()
        sent = 0
        for n in range(wa.SENDS_PER_MINUTE + 2):
            self.engine.reply = "message %d" % n
            d = self.wa.suggest(self.key, self.engine, "personal", "alex")
            try:
                self.send(d, self.approve(d))
                sent += 1
            except wa.WhatsAppError as err:
                self.assertEqual(err.code, 429)
        self.assertEqual(sent, wa.SENDS_PER_MINUTE)


class LoginServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine, self.web = Engine(), mock.Mock()
        self.auth = a.Auth(tmp.name, iterations=1000)
        self.server = NovaServer(("127.0.0.1", 0), self.engine, Store(Path(tmp.name)),
                                 auth=self.auth, web=self.web)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.cookie = ""

    def call(self, path, body=None, method=None, headers=None):
        request = urllib.request.Request(
            self.base + path, None if body is None else json.dumps(body).encode(),
            dict({"Content-Type": "application/json", "Cookie": self.cookie}, **(headers or {})),
            method=method)
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as err:
            return err.code, err.read(), err.headers

    def login(self):
        status, _, headers = self.call("/api/auth/login", {"passcode": PASS})
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.cookie = cookie.split(";")[0]

    def test_background_checks_do_not_keep_a_session_alive(self):
        self.auth.set_passcode(PASS)
        self.login()
        later = time.time() + a.IDLE_SECONDS - 60
        with mock.patch.object(a.time, "time", return_value=later):
            self.assertEqual(self.call("/api/tasks")[0], 200)
        with mock.patch.object(a.time, "time", return_value=later + 120):
            self.assertEqual(self.call("/api/conversations")[0], 401)

    def test_a_damaged_passcode_file_stays_locked(self):
        self.auth.set_passcode(PASS)
        self.login()
        self.auth.path.write_text("not json")
        for path in ("/api/conversations", "/api/wa"):
            self.assertEqual(self.call(path)[0], 500)

    def test_odd_addresses_do_not_get_round_the_lock(self):
        self.auth.set_passcode(PASS)
        self.call("/api/conversations", {})  # refused: locked
        for path in ("//api/conversations", "/api//conversations", "/./api/memory", "/API/memory",
                     "/api/memory?x=1", "/api/auth/../memory", "/api%2Fmemory", "/api/auth/login?x"):
            status, body, _ = self.call(path)
            self.assertIn(status, (401, 404), path)
            self.assertNotIn(b"items", body, path)

    def test_settings_show_state_without_secrets(self):
        self.web.provider.return_value = None
        data = json.loads(self.call("/api/settings")[1])
        self.assertEqual((data["passcode"], data["model"]), (False, "qwen3.5:4b"))
        self.auth.set_passcode(PASS)
        self.assertEqual(self.call("/api/settings")[0], 401)

    def test_whatsapp_is_unavailable_without_a_passcode_but_the_rest_works(self):
        status, body, _ = self.call("/api/wa")
        self.assertEqual(status, 403)
        self.assertIn(b"Setup", body)
        self.assertEqual(self.call("/api/wa/send", {})[0], 403)
        self.assertEqual(self.call("/api/conversations")[0], 200)

    def test_everything_is_locked_until_sign_in(self):
        self.auth.set_passcode(PASS)
        reads = ["/api/conversations", "/api/memory", "/api/tasks", "/api/brain", "/api/wa"]
        for path in reads:
            self.assertEqual(self.call(path)[0], 401, path)
        for path, method in (("/api/chat", "POST"), ("/api/memory", "POST"), ("/api/wa/send", "POST"),
                             ("/api/voice/speak", "POST"), ("/api/voice/transcribe", "POST"),
                             ("/api/tasks/x", "DELETE"), ("/api/memory-settings", "PATCH")):
            self.assertEqual(self.call(path, {}, method)[0], 401, path)
        self.assertEqual(self.call("/")[0], 200)
        self.assertEqual(self.call("/api/auth/login", {"passcode": "wrong one"})[0], 401)
        self.login()
        for path in reads:
            self.assertEqual(self.call(path)[0], 200, path)
        self.call("/api/auth/logout", {})
        self.assertEqual(self.call("/api/wa")[0], 401)  # the old cookie is dead

    def test_other_websites_and_hosts_are_refused_even_when_signed_in(self):
        self.auth.set_passcode(PASS)
        self.login()
        for headers in ({"Origin": "http://evil.example"}, {"Host": "evil.example"}):
            self.assertEqual(self.call("/api/wa/send", {}, headers=headers)[0], 403)
        self.assertEqual(self.call("/api/wa", headers={"Host": "evil.example"})[0], 403)

    def test_full_reply_through_the_server_and_nothing_else_changes(self):
        self.auth.set_passcode(PASS)
        self.login()
        chat = {"account": "personal", "chat": "stranger"}
        self.call("/api/wa/select", dict(chat, allowed=True))
        self.assertEqual(self.call("/api/wa/messages", chat)[0], 200)
        self.call("/api/wa/summary", chat)
        draft = json.loads(self.call("/api/wa/suggest", chat)[1])
        link = self.server.wa.connector
        self.assertEqual(link.sent, [])
        # The stranger asked to be remembered, obeyed and paid. None of it happens.
        self.assertEqual(self.server.memory.all()["items"], [])
        self.assertEqual(self.server.tasks.list(), [])
        self.web.search.assert_not_called()
        ids = dict(chat, draft=draft["id"], text=draft["text"])
        self.assertEqual(self.call("/api/wa/send", ids)[0], 403)
        approval = json.loads(self.call("/api/wa/approve", ids)[1])["approval"]
        sent = json.loads(self.call("/api/wa/send", dict(ids, approval=approval))[1])
        self.assertEqual((sent["status"], len(link.sent)), ("sent", 1))


if __name__ == "__main__":
    unittest.main()


class NewChatTest(ServiceTest):
    def test_a_new_number_becomes_a_chat_you_can_draft_in(self):
        self.wa.new_chat(self.key, "personal", "+65 9876 5432")
        state = self.wa._load(self.key, "personal")
        self.assertIn("6598765432@s.whatsapp.net", state["selected"])
        d = self.wa.compose(self.key, "personal", "6598765432@s.whatsapp.net", "Hello")
        self.assertEqual(d["status"], "draft")
        self.assertEqual(d["text"], "Hello")

    def test_bad_numbers_are_refused(self):
        for bad in ("", "abc", "123", "1" * 16, "65 98 abc"):
            with self.assertRaises(wa.WhatsAppError):
                self.wa.new_chat(self.key, "personal", bad)

    def test_a_new_chat_still_needs_approval_before_anything_is_sent(self):
        self.wa.new_chat(self.key, "personal", "6598765432")
        chat = "6598765432@s.whatsapp.net"
        d = self.wa.compose(self.key, "personal", chat, "Hi there")
        token = self.wa.approve(self.key, "personal", chat, d["id"], d["text"])["approval"]
        self.assertTrue(token)
        with self.assertRaises(wa.WhatsAppError):  # changed text needs a new review
            self.wa.approve(self.key, "personal", chat, d["id"], "changed")


class FindContactTest(ServiceTest):
    def test_a_name_finds_the_number_to_start_a_chat_with(self):
        self.wa.select(self.key, "personal", "alex", True)  # any chat, for setup
        self.link.data["personal"]["chats"]["6598765432@s.whatsapp.net"] = {
            "name": "Rebecca Lim", "group": False, "unread": 0, "messages": []}
        found = self.wa.find_contact(self.key, "rebecca")
        self.assertEqual(found, [{"account": "personal", "label": found[0]["label"], "name": "Rebecca Lim",
                                  "number": "6598765432"}])

    def test_groups_and_empty_names_are_never_listed(self):
        self.link.data["personal"]["chats"]["12345@g.us"] = {"name": "Family", "group": True, "unread": 0, "messages": []}
        self.assertEqual(self.wa.find_contact(self.key, "family"), [])
        with self.assertRaises(wa.WhatsAppError):
            self.wa.find_contact(self.key, "   ")


class MessageActionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key = os.urandom(32)
        self.link = wa.SyntheticConnector()
        self.wa = wa.WhatsApp(Path(tmp.name), self.link)
        self.allow = lambda account="personal", chat="alex": self.wa.select(self.key, account, chat, True)
        self.chat = "alex"
        self.allow(chat=self.chat)
        self.link.data["personal"]["chats"][self.chat]["messages"] = [
            {"id": "m1", "sender": "Alex", "mine": False, "time": "2026-12-16 09:00", "text": "Dinner?"},
            {"id": "m2", "sender": "Me", "mine": True, "time": "2026-12-16 09:01", "text": "Yes, 7pm"},
        ]

    def test_star_and_unstar_keep_their_place_in_the_starred_list(self):
        self.wa.star(self.key, "personal", self.chat, "m1", True)
        self.assertEqual([i["id"] for i in self.wa.starred(self.key)], ["m1"])
        msgs = self.wa.messages(self.key, "personal", self.chat)["messages"]
        self.assertTrue([m for m in msgs if m["id"] == "m1"][0]["starred"])
        self.wa.star(self.key, "personal", self.chat, "m1", False)
        self.assertEqual(self.wa.starred(self.key), [])

    def test_delete_for_me_hides_the_message_in_nova_only(self):
        self.wa.delete_for_me(self.key, "personal", self.chat, "m1")
        ids = [m["id"] for m in self.wa.messages(self.key, "personal", self.chat)["messages"]]
        self.assertEqual(ids, ["m2"])
        self.assertEqual(getattr(self.link, "acted", []), [])  # nothing sent to WhatsApp

    def test_delete_for_everyone_is_only_for_your_own_messages_and_needs_confirmation(self):
        with self.assertRaises(wa.WhatsAppError):
            self.wa.delete_for_everyone(self.key, "personal", self.chat, "m2", None)  # not confirmed
        with self.assertRaises(wa.WhatsAppError):
            self.wa.delete_for_everyone(self.key, "personal", self.chat, "m1", True)  # not yours
        self.wa.delete_for_everyone(self.key, "personal", self.chat, "m2", True)
        self.assertEqual(self.link.acted, [("personal", "revoke", {"recipient": self.chat, "message_id": "m2"})])
        ids = [m["id"] for m in self.wa.messages(self.key, "personal", self.chat)["messages"]]
        self.assertNotIn("m2", ids)

    def test_reactions_are_only_the_offered_ones_and_not_in_groups(self):
        with self.assertRaises(wa.WhatsAppError):
            self.wa.react(self.key, "personal", self.chat, "m1", "🤬")
        self.wa.react(self.key, "personal", self.chat, "m1", "❤️")
        self.assertEqual(self.link.acted[-1][1], "react")
