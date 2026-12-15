"""Monthly licence codes for the Personal edition: signed offline, refused once the last day has passed."""
import datetime
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nova import licence, updates
from tests.test_integrations import AccountsTest, Nova, PASS

ROOT = Path(__file__).resolve().parent.parent
import sys  # noqa: E402
sys.path.insert(0, str(ROOT / "tools"))
import make_licence  # noqa: E402
import make_update  # noqa: E402

KEYS = None
TODAY = datetime.date(2027, 1, 10)


def setUpModule():
    global KEYS
    if not shutil.which("openssl"):
        raise unittest.SkipTest("openssl is needed to make test keys")
    KEYS = tempfile.TemporaryDirectory()
    make_update.new_key(Path(KEYS.name) / "mine", passphrase=False)
    make_update.new_key(Path(KEYS.name) / "theirs", passphrase=False)


def tearDownModule():
    if KEYS:
        KEYS.cleanup()


def private(name="mine"):
    return Path(KEYS.name) / name / "nova-update-private.pem"


def key(name="mine"):
    return updates.load_key(Path(KEYS.name) / name / "nova-update-public.json")


def code(until="2027-01-31", holder="Customer 7", name="mine"):
    return licence.make(make_licence.sign_with(private(name)), holder, until)


class LicenceCodeTest(unittest.TestCase):
    def test_a_good_code_works_up_to_and_including_its_last_day(self):
        holder, until = licence.check(code(), key(), datetime.date(2027, 1, 31))
        self.assertEqual((holder, until.isoformat()), ("Customer 7", "2027-01-31"))

    def test_the_day_after_the_last_day_is_refused(self):
        with self.assertRaisesRegex(licence.LicenceError, "ended on 2027-01-31"):
            licence.check(code(), key(), datetime.date(2027, 2, 1))

    def test_a_code_from_another_key_is_refused(self):
        with self.assertRaisesRegex(licence.LicenceError, "not valid for this NOVA"):
            licence.check(code(name="theirs"), key(), TODAY)

    def test_an_edited_code_is_refused(self):
        body, sig = code()[len(licence.PREFIX):].split(".")
        forged = licence.make(lambda message: b"\x00" * 384, "Customer 7", "2099-12-31")
        self.assertNotEqual(forged, code())
        with self.assertRaises(licence.LicenceError):
            licence.check(licence.PREFIX + body + "." + sig[:-2] + "AA", key(), TODAY)
        with self.assertRaises(licence.LicenceError):
            licence.check(forged, key(), TODAY)  # signed with nothing real

    def test_rubbish_is_refused_without_a_crash(self):
        for text in ("", "hello", "NOVA1.abc", "NOVA1.!!.??", "NOVA1." + "a" * 40 + ".b"):
            with self.assertRaises(licence.LicenceError):
                licence.check(text, key(), TODAY)


class LicenceStatusTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_off_when_the_build_has_no_public_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(licence.status(self.dir)["enforced"], False)
            self.assertEqual(licence.status(self.dir)["valid"], True)

    def test_no_code_yet_then_activate_then_valid_then_expired(self):
        with mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": str(Path(KEYS.name) / "mine" / "nova-update-public.json")}):
            self.assertEqual(licence.status(self.dir, TODAY)["valid"], False)
            self.assertIn("Paste", licence.status(self.dir, TODAY)["message"])
            with self.assertRaises(licence.LicenceError):
                licence.activate(self.dir, code(until="2027-01-01"), TODAY)  # expired codes are not kept
            self.assertEqual(licence.status(self.dir, TODAY)["valid"], False)
            result = licence.activate(self.dir, code(), TODAY)
            self.assertEqual((result["valid"], result["until"]), (True, "2027-01-31"))
            self.assertEqual(licence.status(self.dir, datetime.date(2027, 2, 1))["valid"], False)
            saved = json.loads((self.dir / "licence.json").read_text(encoding="utf-8"))
            self.assertIn("code", saved)

    def test_a_heads_up_appears_only_in_the_last_week(self):
        with mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": str(Path(KEYS.name) / "mine" / "nova-update-public.json")}):
            licence.activate(self.dir, code(until="2027-01-31"), TODAY)
            early = licence.status(self.dir, datetime.date(2027, 1, 20))  # 11 days left
            self.assertEqual(early["days_left"], 11)
            self.assertNotIn("warning", early)
            soon = licence.status(self.dir, datetime.date(2027, 1, 24))  # 7 days left
            self.assertEqual(soon["warning"], "Your NOVA licence ends in 7 days (2027-01-31) - Contact the support to renew it")
            self.assertIn("tomorrow", licence.status(self.dir, datetime.date(2027, 1, 30))["warning"])
            self.assertIn("today", licence.status(self.dir, datetime.date(2027, 1, 31))["warning"])
            after = licence.status(self.dir, datetime.date(2027, 2, 1))
            self.assertEqual(after["valid"], False)
            self.assertIn("ended on 2027-01-31", after["message"])
            self.assertNotIn("warning", after)


class Reply:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n): return self.body


class FetchTest(unittest.TestCase):
    CID = "abcdefghijklmnop1234"

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.pub = mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": str(Path(KEYS.name) / "mine" / "nova-update-public.json")})
        self.pub.start()
        self.addCleanup(self.pub.stop)
        self.now = datetime.datetime(2026, 12, 15, 8, 0, tzinfo=datetime.timezone.utc)
        self.asked = []

    def opener(self, body):
        def open_(request, timeout=0):
            self.asked.append(request.full_url)
            return Reply(body)
        return open_

    def test_customer_id_is_checked_and_kept_without_a_name(self):
        with self.assertRaises(licence.LicenceError):
            licence.set_customer(self.dir, "short")
        licence.set_customer(self.dir, self.CID)
        self.assertEqual(json.loads((self.dir / "licence.json").read_text())["customer"], self.CID)

    def test_a_published_code_is_fetched_and_kept(self):
        licence.set_customer(self.dir, self.CID)
        ok = licence.refresh(self.dir, today=TODAY, now=self.now, opener=self.opener(code().encode()))
        self.assertTrue(ok)
        self.assertTrue(self.asked[0].endswith("/licences/%s.txt" % self.CID))
        self.assertTrue(licence.status(self.dir, TODAY)["valid"])

    def test_refused_when_forged_too_big_or_expired(self):
        licence.set_customer(self.dir, self.CID)
        self.assertFalse(licence.refresh(self.dir, today=TODAY, now=self.now, opener=self.opener(code(name="theirs").encode())))
        self.assertFalse(licence.refresh(self.dir, today=TODAY, now=self.now + datetime.timedelta(days=2),
                                         opener=self.opener(b"x" * 5000)))
        self.assertFalse(licence.refresh(self.dir, today=datetime.date(2027, 9, 1), now=self.now + datetime.timedelta(days=4),
                                         opener=self.opener(code().encode())))
        self.assertNotIn("code", json.loads((self.dir / "licence.json").read_text()))

    def test_asks_at_most_about_once_a_day_and_never_without_an_ID(self):
        self.assertFalse(licence.refresh(self.dir, today=TODAY, now=self.now, opener=self.opener(code().encode())))
        licence.set_customer(self.dir, self.CID)
        licence.refresh(self.dir, today=TODAY, now=self.now, opener=self.opener(b""))
        licence.refresh(self.dir, today=TODAY, now=self.now + datetime.timedelta(hours=3), opener=self.opener(code().encode()))
        self.assertEqual(len(self.asked), 1)

    def test_offline_keeps_what_there_is(self):
        licence.set_customer(self.dir, self.CID)
        def down(request, timeout=0):
            raise OSError("no network")
        self.assertFalse(licence.refresh(self.dir, today=TODAY, now=self.now, opener=down))


class CustomerIdOnScreenTest(AccountsTest):
    def test_customer_id_can_be_given_while_locked(self):
        pub = str(Path(KEYS.name) / "mine" / "nova-update-public.json")
        with mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": pub}):
            nova = Nova(self, False)
            self.assertEqual(nova.call("/api/licence/activate", {"code": code()})[0], 200)
            self.assertEqual(nova.call("/api/setup/passcode", {"passcode": PASS})[0], 200)
            nova.cookie = ""
            self.assertEqual(nova.call("/api/licence/customer", {"customer_id": "bad"})[0], 400)
            self.assertEqual(nova.call("/api/licence/customer", {"customer_id": "abcdefghijklmnop1234"})[0], 200)


class LicenceGateTest(AccountsTest):
    def test_personal_copy_stops_until_a_valid_code_is_pasted(self):
        pub = str(Path(KEYS.name) / "mine" / "nova-update-public.json")
        with mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": pub}):
            nova = Nova(self, False)  # a brand-new copy: no passcode yet, and no licence
            self.assertEqual(nova.call("/api/setup/passcode", {"passcode": PASS})[0], 402)  # licence comes first
            self.assertEqual(nova.call("/api/licence", method="GET")[1]["valid"], False)
            self.assertEqual(nova.call("/api/licence/activate", {"code": "junk"})[0], 400)
            self.assertEqual(nova.call("/api/licence/activate", {"code": code()})[0], 200)
            self.assertEqual(nova.call("/api/setup/passcode", {"passcode": PASS})[0], 200)
            self.assertEqual(nova.call("/api/chatgpt", method="GET")[0], 200)
            with mock.patch("nova.licence._today", return_value=datetime.date(2027, 2, 1)):
                self.assertEqual(nova.call("/api/chatgpt", method="GET")[0], 402)  # the day after the last day
                self.assertEqual(nova.call("/api/licence", method="GET")[1]["valid"], False)  # still reachable
                self.assertEqual(nova.call("/api/licence/activate", {"code": code(until="2027-03-31")})[0], 200)
                self.assertEqual(nova.call("/api/chatgpt", method="GET")[0], 200)  # a new code brings it back

    def test_a_code_can_be_pasted_while_nova_is_locked(self):
        pub = str(Path(KEYS.name) / "mine" / "nova-update-public.json")
        with mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": pub}):
            nova = Nova(self, False)
            self.assertEqual(nova.call("/api/licence/activate", {"code": code()})[0], 200)
            self.assertEqual(nova.call("/api/setup/passcode", {"passcode": PASS})[0], 200)
            (nova.server.store.directory / "licence.json").unlink()  # the licence has gone missing
            nova.cookie = ""  # locked: no passcode session
            self.assertEqual(nova.call("/api/licence/activate", {"code": code()})[0], 200)
            self.assertEqual(nova.call("/api/licence/activate", {"code": "junk"})[0], 400)

    def test_customer_edition_is_not_locked_by_it(self):
        pub = str(Path(KEYS.name) / "mine" / "nova-update-public.json")
        with mock.patch.dict(os.environ, {"NOVA_UPDATE_KEY": pub}):
            nova = self.nova(customer=True)
            self.assertNotEqual(nova.call("/api/accounts/status", method="GET")[0], 402)


if __name__ == "__main__":
    unittest.main()
