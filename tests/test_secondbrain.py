import tempfile
import unittest
from pathlib import Path

from nova import secondbrain as sb

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40
PDF = b"%PDF-1.4\n" + b"0" * 40
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\0" * 40


class SecondBrainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.brain = sb.SecondBrain(Path(tmp.name).resolve() / "second")

    def test_notes_tags_and_search(self):
        a = self.brain.add("Visa renewal form", ["Travel, Papers"])
        self.brain.add("Dinner ideas")
        self.assertEqual(a["tags"], ["travel", "papers"])
        found = self.brain.list(query="visa")["items"]
        self.assertEqual([i["id"] for i in found], [a["id"]])
        self.assertEqual([i["id"] for i in self.brain.list(tag="papers")["items"]], [a["id"]])
        self.assertEqual(self.brain.list(query="nothing here")["items"], [])

    def test_pinned_entries_come_first(self):
        first = self.brain.add("old note")
        self.brain.add("new note")
        self.brain.update(first["id"], {"pinned": True})
        self.assertEqual(self.brain.list()["items"][0]["id"], first["id"])

    def test_pictures_pdfs_and_videos_are_stored_and_come_back_unchanged(self):
        item = self.brain.add("Receipts")
        for name, data in (("scan.png", PNG), ("form.pdf", PDF), ("clip.mp4", MP4)):
            self.brain.add_file(item["id"], name, data)
        entry = self.brain.list()["items"][0]
        self.assertEqual([f["kind"] for f in entry["files"]], ["image", "document", "video"])
        self.assertEqual(self.brain.file(item["id"], entry["files"][1]["id"])[0], PDF)

    def test_a_file_is_judged_by_what_is_inside_not_its_name(self):
        item = self.brain.add("x")
        with self.assertRaises(sb.SecondBrainError):
            self.brain.add_file(item["id"], "photo.png", b"<html>not a picture</html>")
        with self.assertRaises(sb.SecondBrainError):
            self.brain.add_file(item["id"], "notes.pdf", b"MZ" + b"\0" * 50)

    def test_deleting_an_entry_removes_its_files(self):
        item = self.brain.add("x")
        stored = self.brain.add_file(item["id"], "scan.png", PNG)
        self.brain.delete(item["id"])
        self.assertEqual(self.brain.list()["items"], [])
        self.assertFalse(self.brain._path(item["id"], stored["id"]).exists())

    def test_bad_ids_and_oversized_files_are_refused(self):
        with self.assertRaises(sb.SecondBrainError):
            self.brain.update("../../etc", {"text": "x"})
        item = self.brain.add("x")
        with self.assertRaises(sb.SecondBrainError):
            self.brain.add_file(item["id"], "big.png", PNG + b"0" * sb.MAX_FILE)


if __name__ == "__main__":
    unittest.main()
