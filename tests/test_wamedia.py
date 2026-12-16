import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nova import wamedia
from nova import whatsapp as wa

PNG = wa.SyntheticConnector._png()
MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 40
OPUS = b"OggS" + b"\x00" * 24 + b"OpusHead" + b"\x00" * 30


class SniffTest(unittest.TestCase):
    def test_type_comes_from_the_contents_not_the_name(self):
        self.assertEqual(wamedia.sniff(PNG), ("image", "png"))
        self.assertEqual(wamedia.sniff(b"\xff\xd8\xff\xe0" + b"\0" * 20), ("image", "jpg"))
        self.assertEqual(wamedia.sniff(MP4), ("video", "mp4"))
        self.assertEqual(wamedia.sniff(b"\x00\x00\x00\x14ftypqt  " + b"\0" * 20), ("video", "mov"))
        self.assertEqual(wamedia.sniff(b"\x00\x00\x00\x14ftypheic" + b"\0" * 20), ("image", "heic"))
        self.assertEqual(wamedia.sniff(OPUS), ("audio", "ogg"))
        for other in (b"<svg onload=alert(1)>", b"<html></html>", b"MZ\x90\x00", b"#!/bin/sh\n", b""):
            self.assertEqual(wamedia.sniff(other), (None, None))

    def test_only_pictures_video_and_voice_notes_can_be_prepared(self):
        self.assertEqual(wamedia.prepare_outgoing(PNG), ("image", "png", PNG))
        self.assertEqual(wamedia.prepare_outgoing(MP4)[:2], ("video", "mp4"))
        for bad in (b"<svg></svg>", b"", b"MZ" + b"\0" * 100):
            with self.assertRaises(wamedia.MediaError):
                wamedia.prepare_outgoing(bad)
        with self.assertRaises(wamedia.MediaError) as big:
            wamedia.prepare_outgoing(PNG + b"\0" * wamedia.MAX_MEDIA)
        self.assertEqual(big.exception.code, 413)
        with self.assertRaises(wamedia.MediaError):  # "voice note" of a picture
            wamedia.prepare_outgoing(PNG, voice=True)

    def test_voice_notes_are_ogg_opus_and_otherwise_need_ffmpeg(self):
        self.assertEqual(wamedia.prepare_outgoing(OPUS, voice=True), ("audio", "ogg", OPUS))  # already right
        webm = b"\x1aE\xdf\xa3" + b"\0" * 60
        with mock.patch.object(wamedia, "find_tool", return_value=None):
            with self.assertRaises(wamedia.MediaError) as err:
                wamedia.prepare_outgoing(webm, voice=True)
        self.assertIn("ffmpeg", str(err.exception))
        seen = []
        def fake(command, timeout):
            seen.append(command)
            Path(command[-1]).write_bytes(OPUS)
            return True
        with mock.patch.object(wamedia, "find_tool", return_value="/x/ffmpeg"), mock.patch.object(wamedia, "_run", side_effect=fake):
            self.assertEqual(wamedia.prepare_outgoing(webm, voice=True), ("audio", "ogg", OPUS))
        self.assertEqual(seen[0][0], "/x/ffmpeg")
        self.assertIn("libopus", seen[0])  # a list of arguments: nothing is run through a shell

    def test_only_real_files_inside_the_folder_are_shown(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "store"
            base.mkdir()
            good = base / "a.png"
            good.write_bytes(PNG)
            outside = Path(tmp) / "b.png"
            outside.write_bytes(PNG)
            link = base / "c.png"
            link.symlink_to(outside)
            self.assertTrue(wamedia.inside(base, good))
            self.assertFalse(wamedia.inside(base, outside))
            self.assertFalse(wamedia.inside(base, link))
            self.assertFalse(wamedia.inside(base, base / ".." / "b.png"))
            self.assertEqual(wamedia.playable(good)[1:], ("png", "image/png"))
            fake = base / "d.png"
            fake.write_bytes(b"<html><script>alert(1)</script></html>")
            with self.assertRaises(wamedia.MediaError):
                wamedia.playable(fake)


if __name__ == "__main__":
    unittest.main()


class PdfTest(unittest.TestCase):
    PDF = b"%PDF-1.7\n" + b"0" * 40

    def test_a_pdf_is_recognised_by_its_contents(self):
        self.assertEqual(wamedia.sniff(self.PDF), ("document", "pdf"))

    def test_a_pdf_is_sent_unchanged_as_a_document(self):
        self.assertEqual(wamedia.prepare_outgoing(self.PDF), ("document", "pdf", self.PDF))

    def test_a_pdf_renamed_to_a_picture_is_still_a_pdf(self):
        self.assertEqual(wamedia.sniff(self.PDF)[1], "pdf")  # the name never decides

    def test_a_pdf_is_never_shown_from_a_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "incoming.pdf"
            path.write_bytes(self.PDF)
            with self.assertRaises(wamedia.MediaError):
                wamedia.playable(path)
