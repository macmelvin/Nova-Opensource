"""Backup and recovery, with made-up data in temporary folders. Nothing real, nothing online."""
import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from nova import aes, auth as a
from nova import backup, gateway, workflows
from nova.server import NovaServer
from nova.store import Store
from nova.when import now_sg

PASS = "correct horse battery"
OTHER = "seven purple lanterns"
SECRETS = ["tvly-SECRETKEY123", "hunter2-token-value", PASS]


class Qwen:
    def status(self):
        return {"ready": True, "detail": "x"}

    def models(self):
        return {"installed": [], "loaded": []}


def folder(case):
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return Path(tmp.name).resolve()


def nova(case, passcode):
    """A separate NOVA installation with its own folder and passcode."""
    data = folder(case) / "data"
    data.mkdir(mode=0o700)
    auth = a.Auth(data, iterations=1000)
    auth.set_passcode(passcode)
    server = NovaServer(("127.0.0.1", 0), Qwen(), Store(data), auth=auth)
    case.addCleanup(server.server_close)
    server.data = data
    server.master = auth.key(auth.login(passcode))
    return server


class Base(unittest.TestCase):
    def setUp(self):
        self.one = nova(self, PASS)
        self.target = folder(self)
        self.documents = folder(self)
        self.backups = self.one.backups
        self.notices = []
        self.backups.notify = lambda *x: self.notices.append(x)
        self.fill(self.one)
        self.recovery = self.set_up(self.one, self.target)

    def set_up(self, server, target, **options):
        recovery = server.backups.new_key(server.master)
        server.backups.confirm_key(server.master, recovery.split("-")[-1])
        server.backups.configure(str(target), options.get("schedule", "off"), "20:00",
                                 options.get("keep", 10), options.get("documents", True),
                                 options.get("messages", True))
        return recovery

    def fill(self, s):
        cid = s.store.create()["id"]
        s.store.add_exchange(cid, "marigold question", "marigold answer", True)
        s.tasks.create({"title": "marigold task"})
        s.memory.add("My favourite colour is marigold")
        review = s.notes.review(s.master, "business", None, "Marigold note", "private marigold text")
        s.notes.save(s.master, review["change"], review["approval"])
        template = workflows.TEMPLATES["operations-report"]
        flow = s.studio.save(dict(template, sources=[x for x in template["sources"] if x["type"] == "tasks"],
                                  ai=dict(template["ai"], action="none")))
        s.studio.run_now(s.master, flow, s.studio.review(flow)["approval"])
        s.studio.turn_on(flow, s.studio.review(flow)["approval"])
        s.flow = flow
        s.schedule.set(True, "08:00")
        wa = a.subkey(s.master, "whatsapp:business")
        a.write_private(s.data / "whatsapp" / "business.vault", a.seal(
            wa, b'{"selected": {}, "drafts": {}}', "whatsapp:business"))
        (self.documents / "plan.md").write_text("marigold plan")
        (self.documents / ".env").write_text("hunter2-token-value")
        s.workspaces.add_folder("personal", str(self.documents))
        a.write_private(s.data / "tavily.key", b"tvly-SECRETKEY123")
        a.write_private(s.data / "connections.json", json.dumps({
            "mail": [{"address": "me@example.com", "name": "Work", "imap_host": "imap.example.com",
                      "imap_port": 993, "smtp_host": "smtp.example.com", "smtp_port": 465,
                      "allow_send": True}],
            "calendar": {"source": "apple", "allow_changes": True}}).encode())
        a.write_private(s.data / "mcp.json", json.dumps({"servers": {"x": {
            "name": "x", "command": "/bin/x", "args": ["--token", "hunter2-token-value"],
            "enabled": True, "approved": "abc"}}}).encode())
        a.write_private(s.data / "remote" / "config.json", b'{"enabled": true}')

    def make(self):
        entry = self.backups.create(self.one.master)
        self.assertEqual(entry["status"], "ok", entry["error"])
        return self.target / entry["file"]

    def open_zip(self, path):
        out = io.BytesIO()
        backup.decrypt(path, backup.key_bytes(self.recovery), out)
        return zipfile.ZipFile(out)


class KeyTest(unittest.TestCase):
    def test_recovery_key_survives_retyping_and_catches_typos(self):
        key = os.urandom(32)
        text = backup.key_text(key)
        self.assertEqual(backup.key_bytes(text.lower().replace("-", " ")), key)
        wrong = ("A" if text[0] != "A" else "B") + text[1:]
        for bad in (wrong, text[:-5], "", "password", None):
            with self.assertRaises(backup.BackupError):
                backup.key_bytes(bad)


class ContentTest(Base):
    def test_everything_wanted_is_in_and_nothing_secret(self):
        path = self.make()
        names = self.open_zip(path).namelist()
        for start in ("chats/", "tasks/tasks.json", "memory/", "notes/business/", "automations/workflows.json",
                      "automations/outputs/", "automations/runs.json", "whatsapp/", "connections.json",
                      "mcp.json", "documents/personal/0/plan.md"):
            self.assertTrue(any(n.startswith(start) for n in names), start)
        for never in ("auth", "tavily", "device", "remote", "local.json", "index.db", ".env", ".lock"):
            self.assertFalse(any(never in n for n in names), never)
        inside = b"".join(self.open_zip(path).read(n) for n in names)
        for secret in SECRETS:
            self.assertNotIn(secret.encode(), inside)

    def test_nothing_is_readable_in_the_file_or_left_lying_about(self):
        path = self.make()
        raw = path.read_bytes()
        for text in (b"marigold", b"tasks.json", self.recovery.encode()):
            self.assertNotIn(text, raw)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(str(self.target)), [path.name])
        self.assertEqual(list(self.one.data.rglob("*.tmp")), [])
        saved = b"".join(p.read_bytes() for p in (self.one.data / "backup").iterdir())
        self.assertNotIn(self.recovery.encode(), saved)
        self.assertNotIn(backup.key_bytes(self.recovery), saved)

    def test_optional_parts_are_off_unless_chosen(self):
        self.backups.configure(str(self.target), "off", "20:00", 10, False, False)
        names = self.open_zip(self.make()).namelist()
        self.assertFalse([n for n in names if n.startswith(("documents/", "whatsapp/", "mail/"))])

    def test_no_backup_until_the_key_is_confirmed(self):
        self.backups.new_key(self.one.master)
        entry = self.backups.create(self.one.master)
        self.assertEqual(entry["status"], "failed")
        with self.assertRaises(backup.BackupError):
            self.backups.confirm_key(self.one.master, "WRONG")

    def test_showing_the_key_again_needs_the_passcode(self):
        with self.assertRaises(a.AuthError):
            self.backups.reveal_key(self.one.master, "not it at all")
        self.assertEqual(self.backups.reveal_key(self.one.master, PASS), self.recovery)

    def test_the_other_encryption_library_gives_files_either_can_read(self):
        library = "/opt/homebrew/lib/libcrypto.dylib"
        if not os.path.exists(library):
            self.skipTest("no OpenSSL library here")
        openssl = lambda d, k, i, data: aes.openssl_crypto(d, k, i, data, library)
        with mock.patch.object(aes, "cbc", openssl):
            path = self.make()  # written the way Windows would
        self.assertIn("memory/memory.json", self.open_zip(path).namelist())  # read the Mac way


class DamageTest(Base):
    def check(self, path, pattern, key=None):
        with self.assertRaisesRegex(backup.BackupError, pattern):
            self.backups.stage(self.one.master, str(path), key or self.recovery)
        self.assertIsNone(self.backups.overview()["staged"])
        self.assertEqual(list(self.one.data.rglob("open-*.tmp")), [])

    def spoil(self, change):
        path = self.make()
        path.write_bytes(change(bytearray(path.read_bytes())))
        return path

    def test_wrong_recovery_key(self):
        self.check(self.make(), "does not open", backup.key_text(os.urandom(32)))
        self.check(self.make(), "typing mistake", self.recovery[:-3])

    def test_one_changed_byte(self):
        def flip(raw):
            raw[len(raw) // 2] ^= 1
            return bytes(raw)
        self.check(self.spoil(flip), "damaged")

    def test_cut_short_or_added_to(self):
        self.check(self.spoil(lambda r: bytes(r[:-100])), "damaged")
        self.check(self.spoil(lambda r: bytes(r) + b"x"), "damaged")
        self.check(self.spoil(lambda r: bytes(r[:20])), "damaged")
        self.check(self.spoil(lambda r: b""), "not a NOVA backup")

    def test_whole_pieces_removed(self):
        with mock.patch.object(backup, "CHUNK", 512):
            path = self.make()
            raw = path.read_bytes()
            start = len(backup.MAGIC) + 4 + int.from_bytes(raw[8:12], "big")
            first = 5 + int.from_bytes(raw[start:start + 4], "big")
            path.write_bytes(raw[:start] + raw[start + first:])
            self.check(path, "damaged")

    def test_the_readable_header_cannot_be_altered(self):
        self.check(self.spoil(lambda r: bytes(r).replace(b'"created": "20', b'"created": "19')), "damaged")

    def test_newer_versions_are_refused_with_a_clear_message(self):
        self.check(self.spoil(lambda r: bytes(r).replace(b'"format": 1', b'"format": 9')), "newer NOVA")
        with mock.patch.object(backup, "FORMAT", 2):
            self.backups.verify = lambda *x: None
            path = self.make()
        raw = path.read_bytes()
        self.check(path, "newer NOVA")
        self.assertTrue(raw)

    def test_a_crafted_backup_cannot_write_outside(self):
        key = backup.key_bytes(self.recovery)
        for evil in ("../../evil.txt", "documents/personal/0/../../../evil.txt", "auth.json",
                     "documents/personal/0/a\\..\\evil"):
            path = self.target / "crafted.novabak"
            with open(str(path), "wb") as handle:
                stream = backup.Encryptor(handle, key, {"format": 1, "created": "x", "salt": "00",
                                                        "key_id": backup.key_id(key)})
                with zipfile.ZipFile(stream, "w") as z:
                    z.writestr(evil, b"x")
                    z.writestr("manifest.json", json.dumps({
                        "data_version": 1, "created": "2026", "files": {
                            evil: __import__("hashlib").sha256(b"x").hexdigest()}}))
                stream.finish()
            self.check(path, "damaged")
        self.assertEqual(list(self.one.data.parent.rglob("evil*")), [])


class InterruptionTest(Base):
    def test_a_full_disk_leaves_no_backup_and_says_so(self):
        with mock.patch.object(zipfile.ZipFile, "writestr", side_effect=OSError(28, "No space left")):
            entry = self.backups.create(self.one.master)
        self.assertEqual(entry["status"], "failed")
        self.assertIn("No space left", entry["error"])
        self.assertEqual(os.listdir(str(self.target)), [])
        self.assertEqual(self.notices[0][0], "NOVA backup failed")

    def test_being_stopped_half_way_leaves_nothing_that_looks_complete(self):
        with mock.patch.object(backup.Encryptor, "finish", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.backups.create(self.one.master)
        self.assertEqual(os.listdir(str(self.target)), [])
        self.assertEqual(self.backups.overview()["history"][0]["status"], "failed")
        self.assertEqual(self.make().suffix, ".novabak")  # and the next one works

    def test_leftovers_from_a_power_cut_are_ignored_then_cleared(self):
        left = self.target / "nova-backup-20200101-000000-abcdef.partial"
        left.write_bytes(b"half")
        os.utime(str(left), (0, 0))
        self.assertEqual(self.backups.available(), [])
        self.make()
        self.assertFalse(left.exists())

    def test_success_is_only_reported_after_verification(self):
        self.backups.verify = mock.Mock(side_effect=backup.BackupError("This backup is damaged."))
        self.assertEqual(self.backups.create(self.one.master)["status"], "failed")
        self.assertEqual(os.listdir(str(self.target)), [])

    def test_data_changing_while_read_is_read_again(self):
        tasks = self.one.data / "tasks" / "tasks.json"
        real = backup._sources
        calls = []

        def meddle(data):
            calls.append(1)
            if len(calls) == 2:
                os.utime(str(tasks), (1, 1))
            return real(data)

        with mock.patch.object(backup, "_sources", meddle):
            self.make()
        self.assertGreaterEqual(len(calls), 4)


class PlaceTest(Base):
    def test_backups_never_go_inside_live_data_or_the_reverse(self):
        for bad in (self.one.data, self.one.data / "backup", self.one.data.parent, "relative", "/nowhere"):
            with self.assertRaises(backup.BackupError):
                self.backups.configure(str(bad), "off", "20:00", 10, False, False)

    def test_live_data_inside_onedrive_is_refused(self):
        with mock.patch.dict(os.environ, {"OneDrive": str(self.one.data.parent)}):
            entry = self.backups.create(self.one.master)
        self.assertIn("inside OneDrive", entry["error"])

    def test_onedrive_is_never_claimed_to_have_synced(self):
        cloud = folder(self) / "OneDrive-Personal" / "NOVA"
        cloud.mkdir(parents=True)
        self.backups.configure(str(cloud), "off", "20:00", 10, False, False)
        entry = self.backups.create(self.one.master)
        self.assertEqual((entry["onedrive"], entry["owner_saw_online"]), (True, False))
        self.backups.saw_online(entry["id"])
        self.assertTrue(self.backups.overview()["last_ok"]["owner_saw_online"])

    def test_old_backups_are_removed_but_nothing_else(self):
        self.backups.configure(str(self.target), "off", "20:00", 2, False, False)
        (self.target / "holiday.novabak").write_bytes(b"not mine")
        (self.target / "notes.txt").write_text("mine")
        made = [self.make() for _ in range(4)]
        self.assertEqual([p.exists() for p in made], [False, False, True, True])
        self.assertTrue((self.target / "holiday.novabak").exists())
        self.assertTrue((self.target / "notes.txt").exists())


class ScheduleTest(Base):
    def setUp(self):
        super().setUp()
        self.backups.configure(str(self.target), "daily", "20:00", 10, False, False)
        self.when = now_sg().replace(hour=21, minute=0) + timedelta(days=1)
        self.backups.now = lambda: self.when

    def test_runs_once_when_due(self):
        self.assertEqual(self.backups.tick(self.one.master)["reason"], "scheduled")
        self.assertIsNone(self.backups.tick(self.one.master))
        self.when += timedelta(days=1)
        self.assertEqual(self.backups.tick(self.one.master)["status"], "ok")

    def test_waits_for_sign_in_and_for_the_computer_in_charge(self):
        self.assertIsNone(self.backups.tick(None))
        self.one.installation.release("abcdef0123456789")
        self.assertIsNone(self.backups.tick(self.one.master))

    def test_weekly_waits_a_week(self):
        self.backups.configure(str(self.target), "weekly", "20:00", 10, False, False)
        self.when += timedelta(days=1)  # today's time had already passed when it was set
        self.assertEqual(self.backups.tick(self.one.master)["status"], "ok")
        self.when += timedelta(days=2)
        self.assertIsNone(self.backups.tick(self.one.master))
        self.when += timedelta(days=5)
        self.assertEqual(self.backups.tick(self.one.master)["status"], "ok")

    def test_copied_settings_schedule_nothing(self):
        self.one.installation.mark = lambda: "another computer"
        self.assertEqual(self.backups.settings()["schedule"], "off")


class RecoveryTest(Base):
    def setUp(self):
        super().setUp()
        self.file = self.make()
        self.two = nova(self, OTHER)  # a separate installation with its own passcode
        self.two.tasks.create({"title": "already on the second computer"})
        self.old_id = self.two.installation.info()["id"]
        self.passcode_file = (self.two.data / "auth.json").read_bytes()

    def restore(self):
        summary = self.two.backups.stage(self.two.master, str(self.file), self.recovery)
        self.two.backups.request("apply")
        self.two.server_close()
        self.assertIsNotNone(backup.apply_pending(self.two.data))
        return summary

    def reopen(self):
        server = NovaServer(("127.0.0.1", 0), Qwen(), Store(self.two.data),
                            auth=a.Auth(self.two.data, iterations=1000))
        self.addCleanup(server.server_close)
        return server

    def titles(self, server):
        return [t["title"] for t in server.tasks.list()]

    def test_checking_changes_nothing(self):
        summary = self.two.backups.stage(self.two.master, str(self.file), self.recovery)
        self.assertEqual((summary["counts"]["chats"], summary["counts"]["notes"],
                          summary["counts"]["documents"]), (1, 1, 1))
        self.assertEqual(self.titles(self.two), ["already on the second computer"])
        self.assertIsNone(backup.apply_pending(self.two.data))
        self.two.backups.cancel()
        self.assertFalse((self.two.data / "restore" / "staging").exists())

    def test_everything_comes_back_on_a_separate_installation(self):
        self.restore()
        s = self.reopen()
        master = self.two.master
        self.assertEqual(self.titles(s), ["marigold task"])
        chat = s.store.get(s.store.list()[0]["id"])
        self.assertIn("marigold answer", json.dumps(chat))
        self.assertIn("marigold", json.dumps(s.memory.all()))
        note = s.notes.list(master, "business")[0]
        self.assertEqual(s.notes.read(master, "business", note["id"])["version"]["text"].strip(),
                         "private marigold text")
        self.assertTrue(s.studio.view(master, self.one.flow))
        self.assertEqual((self.two.data / "auth.json").read_bytes(), self.passcode_file)
        found = list(self.two.data.parent.glob("NOVA restored documents*/personal/0/plan.md"))
        self.assertEqual(found[0].read_text(), "marigold plan")

    def test_the_restored_copy_cannot_act_by_itself(self):
        self.restore()
        s = self.reopen()
        info = s.installation.info()
        self.assertNotIn(info["id"], (self.old_id, self.one.installation.info()["id"]))
        self.assertFalse(s.installation.may_schedule())
        self.assertFalse(any(w["on"] for w in s.studio.overview()["workflows"]))
        s.studio.unlock(self.two.master)
        self.assertEqual(s.studio.tick(), [])
        self.assertFalse(s.remote.settings()["enabled"])
        self.assertFalse((self.two.data / "remote").exists())
        self.assertFalse(s.schedule.get()["enabled"])
        saved = json.loads((self.two.data / "connections.json").read_text())
        self.assertFalse(saved["mail"][0]["allow_send"] or saved["calendar"]["allow_changes"])
        server = json.loads((self.two.data / "mcp.json").read_text())["servers"]["x"]
        self.assertEqual((server["enabled"], "approved" in server), (False, False))

    def test_going_back_brings_the_original_data(self):
        self.restore()
        s = self.reopen()
        s.backups.request("rollback")
        s.server_close()
        backup.apply_pending(self.two.data)
        back = self.reopen()
        self.assertEqual(self.titles(back), ["already on the second computer"])
        self.assertEqual(back.installation.info()["id"], self.old_id)
        self.assertEqual(back.store.list(), [])

    def test_a_restore_cut_off_half_way_finishes_next_time(self):
        self.two.backups.stage(self.two.master, str(self.file), self.recovery)
        self.two.backups.request("apply")
        self.two.server_close()
        real, done = os.rename, []

        def stop_after_two(source, target):
            if len(done) == 2:
                raise KeyboardInterrupt
            done.append(1)
            real(source, target)

        with mock.patch.object(backup.os, "rename", stop_after_two):
            with self.assertRaises(KeyboardInterrupt):
                backup.apply_pending(self.two.data)
        backup.apply_pending(self.two.data)
        self.assertEqual(self.titles(self.reopen()), ["marigold task"])

    def test_only_one_nova_may_apply_a_restore(self):
        first = backup.only_instance(self.two.data)
        self.assertIsNone(backup.only_instance(self.two.data))
        os.close(first)


class AccessTest(unittest.TestCase):
    def test_backup_controls_are_never_available_remotely(self):
        for operation in ("overview", "run", "showkey", "newkey", "check", "apply", "choose", "settings"):
            self.assertFalse(gateway.allowed("POST", "/api/backup/" + operation), operation)


if __name__ == "__main__":
    unittest.main()
