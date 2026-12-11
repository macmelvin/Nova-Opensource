"""Passcode, sign-in sessions and encryption.

A random 256-bit master key encrypts private data. It is stored only in locked form: it
takes your passcode to open it. The open key lives in memory while you are signed in and
is never written anywhere. Forget the passcode and the encrypted data cannot be recovered.

Encryption is macOS's own AES-256 (CommonCrypto) with an HMAC-SHA256 tamper check.

Set or change the passcode in a terminal:  python3 -m nova.auth
"""
import ctypes
import ctypes.util
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path

from . import config

ITERATIONS = 600_000
MIN_LENGTH = 8
IDLE_SECONDS = 8 * 3600
FREE_ATTEMPTS = 5
MAGIC = b"NOVA1"
COMMON = re.compile(r"^(?:password|passw0rd|qwerty|iloveyou|welcome|letmein|abcd|nova)[a-z]{0,2}\d{0,4}[!.]?$", re.I)


class AuthError(Exception):
    def __init__(self, message, code=401):
        super().__init__(message)
        self.code = code


# --- encryption ----------------------------------------------------------------
def _aes(decrypt, key, iv, data):
    """AES-256-CBC through the system library."""
    lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
    crypt = lib.CCCrypt
    crypt.restype = ctypes.c_int32
    crypt.argtypes = [ctypes.c_uint32] * 3 + [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    out = ctypes.create_string_buffer(len(data) + 16)
    moved = ctypes.c_size_t(0)
    status = crypt(1 if decrypt else 0, 0, 1, key, len(key), iv, data, len(data),
                   out, len(out), ctypes.byref(moved))
    if status:
        raise AuthError("Encryption failed (%d)." % status, 500)
    return out.raw[:moved.value]


def subkey(key, purpose):
    return hmac.new(key, purpose.encode(), hashlib.sha256).digest()


def seal(key, data, context):
    """Encrypt. `context` names what this is, so one file cannot pose as another."""
    iv = os.urandom(16)
    body = _aes(False, subkey(key, "encrypt"), iv, data)
    return MAGIC + iv + body + _tag(key, context, iv + body)


def unseal(key, blob, context):
    iv_body, tag = blob[len(MAGIC):-32], blob[-32:]
    if not blob.startswith(MAGIC) or len(iv_body) < 32 or not hmac.compare_digest(
            tag, _tag(key, context, iv_body)):
        raise AuthError("Encrypted data could not be opened: wrong key, or the file was changed.", 500)
    return _aes(True, subkey(key, "encrypt"), iv_body[:16], iv_body[16:])


def _tag(key, context, data):
    name = context.encode()
    return hmac.new(subkey(key, "check"), len(name).to_bytes(4, "big") + name + data,
                    hashlib.sha256).digest()


def write_private(path, data):
    """Replace a file in one step, readable by this user only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")  # mode 0600
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())  # a power cut must not leave an empty file
    os.replace(tmp, str(path))


# --- passcode and sessions ------------------------------------------------------
class Auth:
    def __init__(self, data_dir, iterations=ITERATIONS):
        self.path = Path(data_dir) / "auth.json"
        self.iterations = iterations
        self.sessions = {}  # token -> [master key, passcode version, last used]
        self.failures = 0
        self.blocked_until = 0
        self.lock = threading.Lock()

    def configured(self):
        return self.path.exists()

    def _saved(self):
        try:
            saved = json.loads(self.path.read_text())
            return (bytes.fromhex(saved["salt"]), int(saved["iterations"]),
                    bytes.fromhex(saved["key"]))
        except (OSError, ValueError, KeyError, TypeError):
            raise AuthError("The passcode file is damaged: %s" % self.path, 500)

    def _open(self, passcode):
        salt, iterations, locked = self._saved()
        derived = hashlib.pbkdf2_hmac("sha256", passcode.encode(), salt, iterations)
        try:
            return unseal(derived, locked, "master key")
        except AuthError:
            return None

    def set_passcode(self, new, old=None):
        if not isinstance(new, str) or len(new) < MIN_LENGTH or len(set(new)) < 4:
            raise AuthError("Use at least %d characters, not all alike." % MIN_LENGTH, 400)
        if COMMON.match(new) or (new.isdigit() and len(new) < 12):
            raise AuthError("That is too easy to guess. A few unrelated words work well.", 400)
        if self.configured():
            master = self._open(old or "")
            if master is None:
                raise AuthError("The current passcode is wrong.")
        else:
            master = os.urandom(32)
        salt = os.urandom(16)
        derived = hashlib.pbkdf2_hmac("sha256", new.encode(), salt, self.iterations)
        write_private(self.path, json.dumps({
            "salt": salt.hex(), "iterations": self.iterations,
            "key": seal(derived, master, "master key").hex()}).encode())

    def login(self, passcode):
        """Return a new session token, slowing down repeated wrong guesses."""
        with self.lock:
            wait = int(self.blocked_until - time.time())
            if wait > 0:
                raise AuthError("Too many wrong passcodes. Wait %d seconds." % wait, 429)
            version = self._saved()[0]
            master = self._open(passcode) if isinstance(passcode, str) else None
            if master is None:
                self.failures += 1
                if self.failures >= FREE_ATTEMPTS:
                    self.blocked_until = time.time() + min(900, 30 * 2 ** (self.failures - FREE_ATTEMPTS))
                raise AuthError("Wrong passcode.")
            self.failures = 0
            now = time.time()
            self.sessions = {t: s for t, s in self.sessions.items() if now - s[2] <= IDLE_SECONDS}
            token = secrets.token_urlsafe(32)
            self.sessions[token] = [master, version, time.time()]
            return token

    def key(self, token, active=True):
        """The master key for a valid session, else None.

        `active` is False for the page's own background checks, so that a tab left open
        does not keep the session alive for ever.
        """
        with self.lock:
            session = self.sessions.get(token)
            if not session or not self.configured():
                return None
            if time.time() - session[2] > IDLE_SECONDS or session[1] != self._saved()[0]:
                del self.sessions[token]
                return None
            if active:
                session[2] = time.time()
            return session[0]

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)


def main():
    os.umask(0o077)
    auth = Auth(config.DATA_DIR)
    print("Changing" if auth.configured() else "Setting", "your NOVA passcode.")
    print("Write it down somewhere safe: encrypted data cannot be recovered without it.")
    old = getpass.getpass("Current passcode: ") if auth.configured() else None
    new = getpass.getpass("New passcode (at least %d characters): " % MIN_LENGTH)
    if getpass.getpass("Type it again: ") != new:
        raise SystemExit("They don't match. Nothing changed.")
    try:
        auth.set_passcode(new, old)
    except AuthError as err:
        raise SystemExit("%s Nothing changed." % err)
    print("Saved. NOVA now asks for it; no restart needed.")


if __name__ == "__main__":
    main()
