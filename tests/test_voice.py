import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path

from nova.server import NovaServer
from nova.store import Store
from nova.voice import MAX_AUDIO_BYTES, Voice, VoiceError, clean_transcript, plain_text


def wav(seconds=1.0, level=3000, rate=16000, channels=1):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        sample = level.to_bytes(2, "little", signed=True)
        w.writeframes(sample * int(seconds * rate) * channels)
    return out.getvalue()


def fake_whisper(folder, script):
    path = Path(folder) / "whisper-cli"
    path.write_text("#!/bin/sh\ncat >/dev/null\n" + script + "\n")
    path.chmod(0o755)
    model = Path(folder) / "model.bin"
    model.write_bytes(b"x")
    return Voice(whisper=str(path), model=model)


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.voice = fake_whisper(self.tmp.name, "echo ' Remember that I like tea.'")

    def code(self, data, voice=None, language="auto"):
        with self.assertRaises(VoiceError) as caught:
            (voice or self.voice).transcribe(data, language)
        return caught.exception.code

    def test_transcribes(self):
        self.assertEqual(self.voice.transcribe(wav())["text"], "Remember that I like tea.")

    def test_rejects_bad_audio(self):
        for data in (b"not audio", b"", wav(rate=44100), wav(channels=2), wav(0.1), wav(63)):
            self.assertEqual(self.code(data), 400)
        self.assertEqual(self.code(wav(), language="fr; rm -rf /"), 400)

    def test_silence_is_not_sent_to_the_recogniser(self):
        self.assertEqual(self.voice.transcribe(wav(level=0))["text"], "")

    def test_recogniser_failure_and_missing_setup(self):
        broken = fake_whisper(self.tmp.name, "exit 1")
        self.assertEqual(self.code(wav(), broken), 502)
        missing = Voice(whisper="/no/such/file", model="/no/such/model")
        self.assertFalse(missing.status()["input"])
        self.assertEqual(self.code(wav(), missing), 503)

    def test_cleans_transcripts(self):
        self.assertEqual(clean_transcript(" [BLANK_AUDIO] (silence) \n"), "")
        self.assertEqual(clean_transcript("以下是普通话的句子。"), "")
        self.assertEqual(clean_transcript("記住我喜歡茶"), "记住我喜歡茶")

    def test_markdown_and_speech_commands_are_not_read(self):
        spoken = plain_text("## Hi\n- **bold** [link](http://x.y) [[volm 1]]\n```\nrm -rf\n```")
        self.assertEqual(spoken, "Hi bold link volm 1 (code is on screen)")

    @unittest.skipUnless(os.path.exists("/usr/bin/say"), "needs macOS")
    def test_speaks(self):
        self.assertEqual(Voice().speak("Hello")[:4], b"RIFF")
        with self.assertRaises(VoiceError):
            Voice().speak("  ")


class VoiceServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        voice = fake_whisper(self.tmp.name, "echo hello")
        self.data = Path(self.tmp.name) / "data"
        self.server = NovaServer(("127.0.0.1", 0), None, Store(self.data), voice=voice)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def post(self, path, body, ctype="audio/wav", headers=None):
        request = urllib.request.Request(self.base + path, body,
                                         dict({"Content-Type": ctype}, **(headers or {})))
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def test_transcribe_endpoint_keeps_no_audio(self):
        status, body = self.post("/api/voice/transcribe?language=en", wav())
        self.assertEqual((status, json.loads(body)["text"]), (200, "hello"))
        saved = [p for p in self.data.rglob("*") if p.is_file()]
        self.assertEqual(saved, [])

    def test_rejects_wrong_type_too_big_and_other_sites(self):
        self.assertEqual(self.post("/api/voice/transcribe", wav(), "text/plain")[0], 415)
        try:
            self.assertEqual(self.post("/api/voice/transcribe", b"0" * (MAX_AUDIO_BYTES + 1))[0], 413)
        except (urllib.error.URLError, ConnectionError):
            pass  # refused before the upload finished
        for headers in ({"Origin": "http://evil.example"}, {"Host": "evil.example"}):
            self.assertEqual(self.post("/api/voice/transcribe", wav(), headers=headers)[0], 403)
            self.assertEqual(self.post("/api/voice/speak", b'{"text":"hi"}',
                                       "application/json", headers)[0], 403)


if __name__ == "__main__":
    unittest.main()
