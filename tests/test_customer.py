"""Customer edition: passcode and encryption required, no WhatsApp or remote access,
backup before an update, and backups only their owner can open. Made-up data."""
import json
import threading
import unittest
from http.client import HTTPConnection

from nova import auth as a
from nova import backup, vault
from nova.server import NovaServer
from nova.store import Store
from tests.test_installer import Engine
from tests.test_release import PASS, temp


class Install:
    """One customer's NOVA, in a temporary folder."""

    def __init__(self, case, customer=True):
        root = temp(case)
        self.data, self.backups = root / "data", root / "backups"
        self.backups.mkdir()
        self.server = NovaServer(("127.0.0.1", 0), Engine(), Store(self.data),
                                 auth=a.Auth(self.data, iterations=1000))
        self.server.customer = customer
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

    def set_up(self):
        self.case.assertEqual(self.call("/api/setup/passcode", {"passcode": PASS})[0], 200)

    def back_up(self):
        master = self.server.studio.key
        recovery = self.server.backups.new_key(master)
        self.server.backups.confirm_key(master, recovery.split("-")[-1])
        self.server.backups.configure(str(self.backups), "off", "20:00", 5, False, False)
        return recovery


class CustomerTest(unittest.TestCase):
    def test_nothing_works_before_a_passcode(self):
        nova = Install(self)
        self.assertEqual(nova.call("/api/tasks", {"title": "x"})[0], 403)
        self.assertEqual(nova.call("/api/tasks", method="GET")[0], 403)
        self.assertEqual(nova.call("/api/setup/migrate", {})[0], 403)
        self.assertEqual(nova.call("/api/setup/status")[0], 200)
        self.assertTrue(nova.call("/api/version", method="GET")[1]["customer"])

    def test_encrypted_from_the_start_and_cannot_be_turned_off(self):
        nova = Install(self)
        nova.set_up()
        self.assertTrue(vault.is_on(nova.data))
        off = {"on": False, "passcode": PASS, "approved": True}
        self.assertEqual(nova.call("/api/setup/encryption", off)[0], 403)
        self.assertTrue(vault.is_on(nova.data))

    def test_older_unencrypted_data_is_encrypted_at_sign_in(self):
        nova = Install(self)
        nova.server.tasks.create({"title": "ultramarine"})
        nova.server.auth.set_passcode(PASS)
        self.assertEqual(nova.call("/api/auth/login", {"passcode": PASS})[0], 200)
        self.assertNotIn(b"ultramarine", (nova.data / "tasks" / "tasks.json").read_bytes())

    def test_no_whatsapp_or_remote_access(self):
        nova = Install(self)
        nova.set_up()
        self.assertEqual(nova.call("/api/wa", method="GET")[0], 403)
        self.assertEqual(nova.call("/api/wa/link", {})[0], 403)
        self.assertEqual(nova.call("/api/remote/enable", {})[0], 403)

    def test_standard_edition_is_unchanged(self):
        nova = Install(self, customer=False)
        self.assertEqual(nova.call("/api/tasks", {"title": "x"})[0], 201)
        # WhatsApp still answers for itself (it asks for a passcode), not "no such feature".
        self.assertNotIn("edition", str(nova.call("/api/wa", method="GET")[1]))


class UpdateBackupTest(unittest.TestCase):
    def test_an_update_needs_a_backup_or_your_say_so(self):
        nova = Install(self)
        nova.set_up()
        status, reply = nova.call("/api/setup/update", {"path": "/nowhere.novaupdate"})
        self.assertEqual(status, 409)
        self.assertIn("backup", reply["error"])

    def test_a_backup_is_made_before_installing(self):
        nova = Install(self)
        nova.set_up()
        nova.back_up()
        nova.call("/api/setup/update", {"path": "/nowhere.novaupdate"})  # the install itself fails
        self.assertEqual(len([p for p in nova.backups.rglob("*") if p.is_file()]), 1)


class RestoreTest(unittest.TestCase):
    def test_a_restore_is_never_unencrypted_on_disk(self):
        old, new = Install(self), Install(self)
        old.set_up()
        old.call("/api/tasks", {"title": "viridian-task"})
        old.call("/api/memory", {"text": "My cat is called Viridian"})
        recovery = old.back_up()
        old.server.backups.create(old.server.studio.key)
        saved = next(p for p in old.backups.rglob("*") if p.is_file())
        new.set_up()
        new.server.backups.stage(new.server.studio.key, str(saved), recovery)
        on_disk = lambda: b"".join(p.read_bytes() for p in new.data.rglob("*") if p.is_file())
        self.assertNotIn(b"viridian", on_disk().lower())  # prepared, not yet applied
        new.server.backups.request("apply")
        vault.forget(new.data)
        self.assertTrue(backup.apply_pending(new.data))
        self.assertNotIn(b"viridian", on_disk().lower())  # applied, nobody signed in yet
        self.assertEqual(new.call("/api/auth/login", {"passcode": PASS})[0], 200)
        self.assertEqual([t["title"] for t in new.call("/api/tasks", method="GET")[1]["tasks"]],
                         ["viridian-task"])


class IndependentBackupTest(unittest.TestCase):
    def test_one_customers_key_cannot_open_anothers_backup(self):
        first, second = Install(self), Install(self)
        keys = []
        for nova, word in ((first, "first-secret"), (second, "second-secret")):
            nova.set_up()
            self.assertEqual(nova.call("/api/tasks", {"title": word})[0], 201)
            keys.append(nova.back_up())
            nova.server.backups.create(nova.server.studio.key)
        self.assertNotEqual(keys[0], keys[1])
        saved = next(p for p in first.backups.rglob("*") if p.is_file())
        self.assertNotIn(b"first-secret", saved.read_bytes())
        with self.assertRaises(backup.BackupError):
            second.server.backups.stage(second.server.studio.key, str(saved), keys[1])
        second.server.backups.stage(second.server.studio.key, str(saved), keys[0])  # its own key works


if __name__ == "__main__":
    unittest.main()
