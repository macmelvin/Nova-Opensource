"""The floating WhatsApp support button: the number lives in the build, never in the code."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nova import support
from tests.test_integrations import AccountsTest, Nova

ROOT = Path(__file__).resolve().parent.parent


def contact_file(directory, content):
    path = Path(directory) / "support_contact.json"
    path.write_text(content, encoding="utf-8")
    return str(path)


class SupportNumberTest(unittest.TestCase):
    def test_a_good_number_is_read_from_the_build_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = contact_file(tmp, json.dumps({"whatsapp": "6591234567"}))
            with mock.patch.dict(os.environ, {"NOVA_SUPPORT_CONTACT": path}):
                self.assertEqual(support.whatsapp(), "6591234567")

    def test_no_file_means_no_button(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NOVA_SUPPORT_CONTACT", None)
            self.assertEqual(support.whatsapp(), "")
        with mock.patch.dict(os.environ, {"NOVA_SUPPORT_CONTACT": "/no/such/file.json"}):
            self.assertEqual(support.whatsapp(), "")

    def test_anything_that_is_not_a_plain_number_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ("+6591234567", "65 9123 4567", "javascript:alert(1)", "6591234567/../x", "1234567", "1" * 16, ""):
                path = contact_file(tmp, json.dumps({"whatsapp": bad}))
                with mock.patch.dict(os.environ, {"NOVA_SUPPORT_CONTACT": path}):
                    self.assertEqual(support.whatsapp(), "", bad)
            for text in ("not json", "[]", "null", '{"whatsapp": 6591234567}'):
                path = contact_file(tmp, text)
                with mock.patch.dict(os.environ, {"NOVA_SUPPORT_CONTACT": path}):
                    # a JSON number is turned into text and checked the same way
                    self.assertIn(support.whatsapp(), ("", "6591234567"), text)

    def test_the_build_check_matches(self):
        self.assertTrue(support.valid("6591234567"))
        self.assertFalse(support.valid("+6591234567"))
        self.assertFalse(support.valid(None))


class SupportEndpointTest(AccountsTest):
    def test_the_version_answer_carries_the_number_only_when_the_build_has_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = contact_file(tmp, json.dumps({"whatsapp": "6591234567"}))
            with mock.patch.dict(os.environ, {"NOVA_SUPPORT_CONTACT": path}):
                self.assertEqual(Nova(self, False).call("/api/version", method="GET")[1]["support_whatsapp"], "6591234567")
            with mock.patch.dict(os.environ, {"NOVA_SUPPORT_CONTACT": "/no/such/file.json"}):
                self.assertEqual(Nova(self, False).call("/api/version", method="GET")[1]["support_whatsapp"], "")

    def test_the_public_code_has_no_phone_number_in_it(self):
        """The repository is public: a number may only arrive through a build file."""
        import re
        digits = re.compile(r"(?<![0-9.\-/#:a-zA-Z_])\+?[0-9]{9,15}(?![0-9a-zA-Z._\-/:])")
        for name in ("nova/support.py", "nova/static/app.js", "tools/build_mac.py"):
            for number in digits.findall((ROOT / name).read_text(encoding="utf-8")):
                self.assertEqual(number, "6591234567", "%s contains a number-like string: %s" % (name, number))


if __name__ == "__main__":
    unittest.main()
