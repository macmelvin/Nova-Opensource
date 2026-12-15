"""The private customer register: names stay private, renewals are found, duplicates are caught."""
import csv
import datetime
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import customers  # noqa: E402


class RegisterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "customers.csv"
        patch = mock.patch.dict(os.environ, {"NOVA_CUSTOMERS": str(self.file)})
        patch.start()
        self.addCleanup(patch.stop)

    def rows(self):
        with self.file.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_a_customer_gets_an_id_and_a_neutral_reference(self):
        row = customers.create("Anna")
        self.assertRegex(row["customer_id"], r"^[A-Za-z0-9]{24}$")
        self.assertEqual(row["reference"], "C0001")
        self.assertEqual(customers.create("Ben")["reference"], "C0002")
        self.assertEqual(oct(self.file.stat().st_mode & 0o777), "0o600")

    def test_the_same_name_is_refused_unless_asked_for(self):
        customers.create("Aether")
        with self.assertRaises(SystemExit) as caught:
            customers.create("aether")
        self.assertIn("already a customer called", str(caught.exception))
        self.assertEqual(len(self.rows()), 1)
        customers.create("Aether", allow_duplicate=True)
        self.assertEqual(len(self.rows()), 2)

    def test_the_default_end_date_is_the_last_day_of_next_month(self):
        self.assertEqual(customers.default_until(datetime.date(2026, 12, 15)), datetime.date(2027, 1, 31))
        self.assertEqual(customers.default_until(datetime.date(2027, 1, 31)), datetime.date(2027, 2, 28))
        self.assertEqual(customers.default_until(datetime.date(2027, 12, 1)), datetime.date(2028, 1, 31))

    def test_who_is_due(self):
        today = datetime.date(2027, 1, 10)
        rows = [{"customer_id": "a", "licensed_until": "2027-01-31"},   # 21 days away
                {"customer_id": "b", "licensed_until": "2027-01-15"},   # 5 days away
                {"customer_id": "c", "licensed_until": ""},             # never issued
                {"customer_id": "d", "licensed_until": "2027-01-05"}]   # already past
        due = [r["customer_id"] for r in customers.due_rows(rows, 7, today)]
        self.assertEqual(due, ["b", "c", "d"])

    def test_new_adds_and_publishes_in_one_step_and_records_the_date(self):
        calls = []
        with mock.patch.object(customers.subprocess, "run", side_effect=lambda cmd, check: calls.append(cmd)):
            customers.main(["new", "Anna", "--until", "2027-01-31"])
        row = self.rows()[0]
        self.assertEqual((row["name"], row["reference"], row["licensed_until"]), ("Anna", "C0001", "2027-01-31"))
        self.assertEqual(calls[0][-2], "C0001")  # only the neutral reference goes into the licence
        self.assertNotIn("Anna", calls[0])
        self.assertEqual(calls[0][-1], "2027-01-31")

    def test_if_publishing_fails_the_customer_is_kept_and_can_be_issued_again(self):
        with mock.patch.object(customers.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "x")):
            with self.assertRaises(SystemExit) as caught:
                customers.main(["new", "Anna"])
        self.assertIn("customer is saved", str(caught.exception))
        row = self.rows()[0]
        self.assertEqual((row["name"], row["licensed_until"]), ("Anna", ""))

    def test_renaming_in_excel_never_changes_the_public_reference(self):
        row = customers.create("Anna")
        rows = customers.load()
        rows[0]["name"] = "Anna Lee (friend)"
        customers.save(rows)
        calls = []
        with mock.patch.object(customers.subprocess, "run", side_effect=lambda cmd, check: calls.append(cmd)):
            customers.main(["issue", row["customer_id"], "--until", "2027-02-28"])
        self.assertEqual(calls[0][-2], "C0001")


if __name__ == "__main__":
    unittest.main()
