"""Pictures, video and voice notes for WhatsApp.

Outgoing files are checked by what is really inside them (never by their name), converted when WhatsApp needs a
different format, and kept in a private folder until they are sent. Incoming files are untrusted: they are only
fetched when you press Show, only shown if they really are a picture, video or sound, and never opened or run.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

MAX_MEDIA = 30 * 1024 * 1024
KINDS = ("image", "video", "audio")
# What NOVA will show from a chat, by the type found inside the file.
SERVED = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp",
          "mp4": "video/mp4", "mov": "video/quicktime", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp3": "audio/mpeg"}
HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1")


class MediaError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def sniff(data):
    """(kind, extension) from the first bytes, or (None, None)."""
    head = bytes(data[:16])
    if head[:3] == b"\xff\xd8\xff":
        return "image", "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image", "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image", "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image", "webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio", "wav"
    if head[:5] == b"%PDF-":
        return "document", "pdf"
    if head[:4] == b"OggS":
        return "audio", "ogg"
    if head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio", "mp3"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "audio", "webm"  # what browsers record; only accepted as a voice note
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in HEIC_BRANDS:
            return "image", "heic"
        if brand == b"qt  ":
            return "video", "mov"
        if brand in (b"M4A ", b"M4B ", b"M4P "):
            return "audio", "m4a"
        return "video", "mp4"
    return None, None


def find_tool(name):
    found = shutil.which(name)
    if found:
        return found
    for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        path = Path(folder) / name
        if path.is_file() and os.access(str(path), os.X_OK):
            return str(path)
    return None


def _run(command, timeout):
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _convert(data, ext, out_ext, command):
    """Runs a converter on a private temporary copy. File names here are fixed, never taken from the user."""
    with tempfile.TemporaryDirectory(prefix="nova-media-") as folder:
        source, target = Path(folder) / ("in." + ext), Path(folder) / ("out." + out_ext)
        source.write_bytes(data)
        if not _run(command(str(source), str(target)), 90) or not target.is_file():
            return None
        return target.read_bytes()


def to_voice_note(data, ext):
    """WhatsApp voice notes are Ogg Opus. Anything else needs ffmpeg."""
    if ext == "ogg" and b"OpusHead" in data[:200]:
        return data
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise MediaError("Voice notes need ffmpeg, which is free: open Setup & updates › Voice input and press "
                         "Install voice programs (or send a recording that is already an .ogg Opus file).", 422)
    done = _convert(data, ext, "ogg", lambda a, b: [
        ffmpeg, "-nostdin", "-y", "-i", a, "-vn", "-map_metadata", "-1", "-c:a", "libopus", "-b:a", "32k",
        "-ar", "48000", "-ac", "1", "-f", "ogg", b])
    if not done:
        raise MediaError("That sound could not be converted to a voice note.", 422)
    return done


def prepare_outgoing(data, voice=False):
    """(kind, extension, bytes) ready to send, or MediaError saying why not."""
    if not data or len(data) > MAX_MEDIA:
        raise MediaError("Choose a file up to 30 MB.", 413)
    kind, ext = sniff(data)
    if kind is None:
        raise MediaError("NOVA can send JPG, PNG, GIF and WebP pictures, MP4 and MOV video, PDF files and voice notes.", 415)
    if kind == "document":  # a PDF goes out as it is; NOVA never opens it
        return "document", "pdf", data
    if voice or kind == "audio":
        if kind != "audio":
            raise MediaError("That is not a sound file.", 415)
        return "audio", "ogg", to_voice_note(data, ext)
    if ext == "heic":  # iPhone photos: macOS converts them itself
        sips = find_tool("sips")
        done = sips and _convert(data, "heic", "jpg", lambda a, b: [sips, "-s", "format", "jpeg", a, "--out", b])
        if not done:
            raise MediaError("That iPhone photo could not be converted. Export it as JPG first.", 422)
        return "image", "jpg", done
    return kind, ext, data


def inside(base, path):
    """True only for a real file (not a link) that sits inside `base`."""
    try:
        base, path = Path(base).resolve(), Path(path)
        return (not path.is_symlink() and path.is_file() and base in path.resolve().parents)
    except OSError:
        return False


def playable(path):
    """(path, extension, content type) for showing an incoming file, or MediaError.
    The type comes from what is inside, so a file cannot pretend to be something else."""
    path = Path(path)
    if path.stat().st_size > MAX_MEDIA * 2:
        raise MediaError("That file is too large to show here.", 413)
    with open(str(path), "rb") as handle:
        kind, ext = sniff(handle.read(16))
    if kind not in KINDS or ext not in SERVED:
        raise MediaError("NOVA only shows pictures, video and voice notes.", 415)
    if ext == "ogg":  # some Mac views cannot play Ogg: use an AAC copy when ffmpeg is there
        ffmpeg, copy = find_tool("ffmpeg"), path.with_suffix(".nova.m4a")
        if copy.is_file() or (ffmpeg and _run([ffmpeg, "-nostdin", "-y", "-i", str(path), "-vn", "-c:a", "aac",
                                               "-b:a", "64k", str(copy)], 60) and copy.is_file()):
            return copy, "m4a", SERVED["m4a"]
    return path, ext, SERVED[ext]
