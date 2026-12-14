"""Optional ChatGPT answers inside NOVA, through the OpenAI API with a key you paste yourself.

Off until a key is saved. This is the one place NOVA itself sends your words to a cloud AI, and it is paid per use
by OpenAI. Only the single message you typed is sent: no memory, documents, chats, email or WhatsApp. NOVA contacts
api.openai.com only, never follows redirects, and never logs or shows the key.
"""
import json
import os
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path

from . import vault
from .auth import AuthError

HOST_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_MODEL = "gpt-6-luna"
# OpenAI is retiring these. A key saved with one of them moves to the default, so ChatGPT keeps working.
RETIRED = ("gpt-4o-mini", "gpt-4o-mini-2024-07-18")
KEY_FORMAT = re.compile(r"sk-[A-Za-z0-9_-]{20,}")
MODEL_FORMAT = re.compile(r"[A-Za-z0-9._:-]{1,60}")
MAX_REPLY_BYTES = 400_000
TIMEOUT = 90
FILE = "openai.key"


class CloudError(Exception):
    def __init__(self, message, code=502):
        super().__init__(message)
        self.code = code


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect())


def _read(data_dir):
    key = os.environ.get("NOVA_OPENAI_KEY", "").strip()
    model = os.environ.get("NOVA_OPENAI_MODEL", "").strip()
    if key:
        return key, model or DEFAULT_MODEL
    try:
        lines = vault.read_text(Path(data_dir) / FILE).splitlines()
    except (OSError, ValueError, AuthError, vault.Locked):
        return "", DEFAULT_MODEL
    return (lines[0].strip() if lines else ""), (lines[1].strip() if len(lines) > 1 and lines[1].strip() else DEFAULT_MODEL)


def _current(data_dir):
    key, model = _read(data_dir)
    return key, DEFAULT_MODEL if model in RETIRED else model


def status(data_dir):
    key, model = _current(data_dir)
    return {"has_key": bool(key), "model": model}


def save(data_dir, key, model=""):
    key, model = str(key or "").strip(), str(model or "").strip() or DEFAULT_MODEL
    if not KEY_FORMAT.fullmatch(key):
        raise CloudError("That does not look like an OpenAI key. It starts with sk-.", 400)
    if not MODEL_FORMAT.fullmatch(model):
        raise CloudError("That is not a model name.", 400)
    vault.write(Path(data_dir) / FILE, (key + "\n" + model + "\n").encode("utf-8"))


def remove(data_dir):
    try:
        (Path(data_dir) / FILE).unlink()
    except FileNotFoundError:
        pass


def ask(data_dir, message):
    """Send one typed message to ChatGPT and return its reply text."""
    message = str(message or "").strip()
    if not message or len(message) > 8000:
        raise CloudError("Type a message of up to 8000 characters.", 400)
    key, model = _current(data_dir)
    if not key:
        raise CloudError("Add your OpenAI key in Setup & updates first.", 409)
    body = {"model": model, "messages": [{"role": "user", "content": message}]}
    if model == DEFAULT_MODEL:
        body["reasoning_effort"] = "none"  # hidden "thinking" is billed as answer text; a chat question doesn't need it
    request = urllib.request.Request(
        HOST_URL, json.dumps(body).encode(),
        {"Content-Type": "application/json", "Authorization": "Bearer " + key,
         "User-Agent": "NOVA-local-assistant"})
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise CloudError("OpenAI rejected the key. Check it, or replace it in Setup & updates.", 403)
        if err.code == 429:
            raise CloudError("OpenAI says too many requests, or the account has no credit left.", 429)
        if err.code == 404:
            raise CloudError("OpenAI does not know that model name. Change it in Setup & updates.", 400)
        raise CloudError("OpenAI is unavailable (error %d)." % err.code)
    except (socket.timeout, TimeoutError):
        raise CloudError("ChatGPT took too long. Try again.", 504)
    except OSError:
        raise CloudError("Couldn't reach the internet. Local chat still works offline.", 503)
    if len(raw) > MAX_REPLY_BYTES:
        raise CloudError("The reply was too large.")
    try:
        text = json.loads(raw)["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise CloudError("OpenAI sent an unreadable reply.")
    if not isinstance(text, str) or not text.strip():
        raise CloudError("OpenAI sent an empty reply.")
    return text.strip()
