"""Local speech: whisper.cpp for listening; macOS `say` or Windows' own voices for speaking.

Microphone audio is held in memory and piped to whisper.cpp: it is never written to
disk or logged. Spoken replies pass through a private temporary file that is deleted
straight away (`say` cannot write to a pipe).
"""
import array
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

from . import config, platforms, wamedia

SAMPLE_RATE = 16000
MIN_SECONDS, MAX_SECONDS = 0.3, 60
MAX_AUDIO_BYTES = 44 + SAMPLE_RATE * 2 * (MAX_SECONDS + 1)
SILENCE_PEAK = 400  # of 32767; quieter than this is a muted or dead microphone
MAX_SPEECH_CHARS = 1000
LANGUAGES = ("auto", "en", "zh")
# Nudges Whisper towards Simplified characters, which commands and replies expect.
CHINESE_PROMPT = "以下是普通话的句子。"
ENGLISH_VOICE, CHINESE_VOICE = "Daniel", "Tingting"
# Command words Whisper may still write in Traditional characters.
SIMPLIFY = (("記住", "记住"), ("記得", "记得"), ("記一下", "记一下"), ("忘記", "忘记"),
            ("記憶", "记忆"), ("別忘了", "别忘了"))


MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin"
MODEL_SHA = "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"
MODEL_BYTES = 190085487


class VoiceError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def read_wav(data):
    """Check the upload is 16 kHz mono 16-bit WAV; return its samples."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SAMPLE_RATE, 1, 2):
                raise VoiceError("Audio must be 16 kHz mono 16-bit WAV.")
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        raise VoiceError("That is not a WAV recording.")
    samples = array.array("h", frames[:len(frames) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def clean_transcript(text):
    text = re.sub(r"\[[^\]]*\]|\((?:silence|music|inaudible|音乐|音樂)[^)]*\)", " ", text, flags=re.I)
    text = " ".join(text.split())
    if text.rstrip("。.") == CHINESE_PROMPT.rstrip("。"):
        return ""  # on noise Whisper can repeat its prompt
    for old, new in SIMPLIFY:
        text = text.replace(old, new)
    return text


def plain_text(text):
    """Strip Markdown so it is not read aloud symbol by symbol."""
    text = re.sub(r"```.*?(?:```|$)", " (code is on screen) ", text, flags=re.S)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"^\s*(?:#{1,6}|>|[-*+])\s+", "", text, flags=re.M)
    text = re.sub(r"[`*_|~]", "", text)
    text = text.replace("[[", "").replace("]]", "")  # `say` treats [[...]] as commands
    return " ".join(text.split())[:MAX_SPEECH_CHARS]


# The built-in Windows speech engine. The text arrives in a file, never inside the script.
WINDOWS_SPEAK = """
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name.StartsWith($env:NOVA_LANGUAGE) } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) } elseif ($env:NOVA_LANGUAGE -eq 'zh') { exit 3 }
$s.SetOutputToWaveFile($env:NOVA_OUT)
$s.Speak([System.IO.File]::ReadAllText($env:NOVA_IN, [System.Text.Encoding]::UTF8))
$s.Dispose()
"""


class Voice:
    def __init__(self, whisper=None, model=None, say=None):
        self.whisper = whisper or config.WHISPER_BIN or shutil.which("whisper-cli") \
            or ("/opt/homebrew/bin/whisper-cli" if platforms.is_mac() else "whisper-cli")
        self.model = Path(model or config.WHISPER_MODEL)
        self.say = say or (shutil.which("say") if platforms.is_mac() else
                          platforms.powershell() if platforms.is_windows() else None)
        self.listening = threading.Lock()
        self.fetching = threading.Lock()
        self.download = {"active": False, "done": 0, "total": 0, "error": ""}
        self.programs = {"active": False, "error": ""}

    def status(self):
        program, model = os.access(self.whisper, os.X_OK), self.model.is_file()
        if program and model:
            detail = ""
        elif not model and config.INSTALLED:
            detail = ("Voice input needs a speech model (190 MB, downloaded once). "
                      "Open Setup & updates › Voice input and press Download.")
        elif not program and platforms.is_mac():
            detail = ("Voice input needs the free whisper.cpp program. Open Setup & updates › Voice input "
                      "and press Install voice programs.")
        elif platforms.is_mac():
            detail = "Voice input is not set up. Open Setup & updates › Voice input."
        else:
            detail = "Voice input needs whisper.cpp and its model: see docs/PLATFORMS.md."
        ffmpeg = wamedia.find_tool("ffmpeg") is not None
        return {"input": program and model, "output": bool(self.say), "program": program, "model": model,
                "ffmpeg": ffmpeg, "brew": wamedia.find_tool("brew") is not None, "programs": dict(self.programs),
                "detail": "" if detail == "" else "%s Typing works as usual." % detail,
                "download": dict(self.download)}

    def get_programs(self, run=subprocess.run):
        """Install the free speech programs with Homebrew, when you press the button."""
        brew = wamedia.find_tool("brew")
        if not brew:
            raise VoiceError("First install Homebrew (free) from brew.sh: download its installer "
                             "package and open it. Then press this again.", 409)
        wanted = [name for name, here in (("whisper-cpp", os.access(self.whisper, os.X_OK)),
                                          ("ffmpeg", wamedia.find_tool("ffmpeg"))) if not here]
        with self.fetching:
            if self.programs["active"]:
                raise VoiceError("The installation is already running.", 409)
            if not wanted:
                raise VoiceError("The voice programs are already installed.", 409)
            self.programs = {"active": True, "error": ""}

        def work():
            error = ""
            try:
                environment = dict(os.environ, NONINTERACTIVE="1", PATH="%s:/usr/bin:/bin:/usr/sbin:/sbin"
                                   % os.path.dirname(brew))
                if run([brew, "install"] + wanted, env=environment, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=1800).returncode:
                    error = "Homebrew could not install them. Check your internet connection and try again."
            except (OSError, subprocess.SubprocessError):
                error = "The installation did not finish. Try again."
            self.programs = {"active": False, "error": error}
        threading.Thread(target=work, daemon=True).start()

    def get_model(self, url=MODEL_URL, sha=MODEL_SHA, size=MODEL_BYTES):
        """Download the speech model once, check its fingerprint, then put it in place."""
        with self.fetching:
            if self.download["active"]:
                raise VoiceError("The download is already running.", 409)
            if self.model.is_file():
                raise VoiceError("The speech model is already there.", 409)
            self.download = {"active": True, "done": 0, "total": size, "error": ""}
        threading.Thread(target=self._fetch, args=(url, sha), daemon=True).start()

    def _fetch(self, url, sha):
        part = self.model.with_name(self.model.name + ".part")
        error = ""
        try:
            self.model.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=60) as reply, open(part, "wb") as out:
                while True:
                    block = reply.read(1 << 20)
                    if not block:
                        break
                    digest.update(block)
                    out.write(block)
                    self.download["done"] += len(block)
            if digest.hexdigest() != sha:
                error = "The download was damaged (its fingerprint did not match). Try again."
            else:
                os.replace(part, self.model)
        except OSError:
            error = "The download stopped. Check your internet connection and try again."
        if error and part.exists():
            part.unlink()
        self.download.update(active=False, error=error)

    def transcribe(self, data, language="auto"):
        if language not in LANGUAGES:
            raise VoiceError("Unsupported language.")
        if not self.status()["input"]:
            raise VoiceError(self.status()["detail"], 503)
        samples = read_wav(data)
        seconds = len(samples) / SAMPLE_RATE
        if seconds < MIN_SECONDS:
            raise VoiceError("Too short. Hold the button while you speak.")
        if seconds > MAX_SECONDS + 1:
            raise VoiceError("Recording is longer than %d seconds." % MAX_SECONDS)
        if max(max(samples), -min(samples)) < SILENCE_PEAK:
            return {"text": "", "seconds": 0}
        command = [self.whisper, "-m", str(self.model), "-f", "-", "-l", language,
                   "-nt", "-np", "-otxt"]
        if language != "en":
            command += ["--prompt", CHINESE_PROMPT]
        if not self.listening.acquire(blocking=False):
            raise VoiceError("Still transcribing the last recording.", 409)
        start = time.time()
        try:
            run = subprocess.run(command, input=data, capture_output=True, timeout=60,
                                 cwd=tempfile.gettempdir())
        except (OSError, subprocess.TimeoutExpired):
            raise VoiceError("Speech recognition failed. Please type instead.", 502)
        finally:
            self.listening.release()
        if run.returncode != 0:
            raise VoiceError("Speech recognition failed. Please type instead.", 502)
        return {"text": clean_transcript(run.stdout.decode("utf-8", "replace")),
                "seconds": round(time.time() - start, 2)}

    def _speak_windows(self, text, language):
        with tempfile.TemporaryDirectory() as folder:
            source, path = Path(folder) / "reply.txt", Path(folder) / "reply.wav"
            source.write_text(text, encoding="utf-8")
            try:
                done = platforms.run_powershell(WINDOWS_SPEAK, {
                    "NOVA_IN": source, "NOVA_OUT": path, "NOVA_LANGUAGE": language})
                if done.returncode == 3:
                    raise VoiceError("Windows has no Chinese voice installed. Add one in "
                                     "Settings > Time & language > Speech.", 503)
                if done.returncode != 0:
                    raise VoiceError("Could not read that aloud.", 502)
                return path.read_bytes()
            except (OSError, subprocess.SubprocessError):
                raise VoiceError("Could not read that aloud.", 502)

    def speak(self, text):
        """Return WAV audio of the text."""
        if not self.say:
            raise VoiceError("Spoken replies are not available on this system.", 503)
        text = plain_text(text) if isinstance(text, str) else ""
        if not text:
            raise VoiceError("Nothing to read.")
        chinese = len(re.findall(r"[一-鿿]", text))
        voice = CHINESE_VOICE if chinese * 8 >= len(text) else ENGLISH_VOICE
        if platforms.is_windows():
            return self._speak_windows(text, "zh" if voice == CHINESE_VOICE else "en")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reply.wav"
            try:
                subprocess.run([self.say, "-v", voice, "--data-format=LEI16@22050",
                                "-o", str(path), "-f", "-"],
                               input=text.encode(), check=True, capture_output=True, timeout=60)
                return path.read_bytes()
            except (OSError, subprocess.SubprocessError):
                raise VoiceError("Could not create speech.", 502)
