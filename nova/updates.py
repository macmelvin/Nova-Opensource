"""Signed software updates, and going back if one fails.

An update is one file (`.novaupdate`): the new program, a list of every file with its
fingerprint, and a signature over that list. NOVA installs it only if the signature was
made with the key whose public half was built into your copy of the app. Without such a
key, updates are refused.

Updates are installed beside your data, never into it, and never change it. The version
that shipped inside the app is always kept, so there is something to go back to.
"""
import hashlib
import hmac
import io
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

from . import DATA_VERSION, __version__
from .auth import write_private

SUFFIX = ".novaupdate"
MAX_BYTES = 100 * 1024 * 1024
FILE = re.compile(r"nova/[A-Za-z0-9_][A-Za-z0-9_.\-]*(/[A-Za-z0-9_][A-Za-z0-9_.\-]*)*")
VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")
# SHA-256 DigestInfo, as used by `openssl dgst -sha256 -sign` (RSA, PKCS#1 v1.5).
DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


class UpdateError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def number(version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise UpdateError("That update has no readable version number.")
    return tuple(int(p) for p in version.split("."))


def load_key(path):
    """The public key built into the app, or None."""
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        n, e = int(saved["n"], 16), int(saved["e"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (n, e) if n.bit_length() >= 2048 and e == 65537 else None


def public_key():
    path = os.environ.get("NOVA_UPDATE_KEY")
    return load_key(path) if path else None


def signed_by(key, message, signature):
    """RSA signature check. The whole expected block is rebuilt and compared, so there is
    nothing to parse and nothing to be lenient about."""
    n, e = key
    size = (n.bit_length() + 7) // 8
    value = int.from_bytes(signature, "big")
    if len(signature) != size or value >= n:
        return False
    tail = b"\x00" + DIGEST_INFO + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(tail) - 2) + tail
    return hmac.compare_digest(pow(value, e, n).to_bytes(size, "big"), expected)


def _manifest(raw, signature, key):
    if key is None:
        raise UpdateError("This copy of NOVA was built without an update key, so it can't "
                          "check that an update is genuine. Updates are off.", 403)
    if not signed_by(key, raw, signature):
        raise UpdateError("This update was not signed with your key, or has been changed. "
                          "It was not installed.", 403)
    try:
        manifest = json.loads(raw)
        assert manifest["app"] == "NOVA"
        number(manifest["version"])
        assert all(FILE.fullmatch(n) and ".." not in n for n in manifest["files"])
        assert "nova/start.py" in manifest["files"]
        int(manifest["data_version"])
    except (ValueError, KeyError, TypeError, AssertionError):
        raise UpdateError("This update file is not valid.")
    return manifest


def read(path, key):
    """(manifest, raw manifest, signature, {name: bytes}) for a genuine, complete update."""
    damaged = UpdateError("This update file is damaged. Get it again.")
    try:
        if Path(path).stat().st_size > MAX_BYTES:
            raise damaged
        with zipfile.ZipFile(str(path)) as archive:
            if sum(i.file_size for i in archive.infolist()) > MAX_BYTES:
                raise damaged
            names = archive.namelist()
            raw, signature = archive.read("update.json"), archive.read("signature")
            manifest = _manifest(raw, signature, key)
            if sorted(names) != sorted(list(manifest["files"]) + ["update.json", "signature"]):
                raise damaged
            files = {name: archive.read(name) for name in manifest["files"]}
    except (OSError, KeyError, zipfile.BadZipFile):
        raise damaged
    for name, content in files.items():
        if hashlib.sha256(content).hexdigest() != manifest["files"][name]:
            raise damaged
    return manifest, raw, signature, files


def build(source, target, version, sign):
    """Pack source/nova into a signed update. `sign(bytes)` returns the signature."""
    source = Path(source)
    files = {}
    for path in sorted((source / "nova").rglob("*")):
        name = path.relative_to(source).as_posix()
        if path.is_file() and "__pycache__" not in name and FILE.fullmatch(name):
            files[name] = path.read_bytes()
    number(version)
    # The version inside the program must say what the update claims to be.
    files["nova/__init__.py"] = re.sub(rb'__version__ = "[^"]*"',
                                       b'__version__ = "%s"' % version.encode(), files["nova/__init__.py"])
    raw = json.dumps({"app": "NOVA", "version": version, "data_version": DATA_VERSION,
                      "files": {n: hashlib.sha256(c).hexdigest() for n, c in files.items()}},
                     sort_keys=True).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("update.json", raw)
        archive.writestr("signature", sign(raw))
        for name, content in files.items():
            archive.writestr(name, content)
    Path(target).write_bytes(buffer.getvalue())


# --- installed versions ------------------------------------------------------------
def state(home):
    """{"current": version or None (the app's own), "previous": ..., "status", "note"}"""
    empty = {"current": None, "previous": None, "status": "ok", "note": ""}
    try:
        return dict(empty, **json.loads((Path(home) / "versions" / "state.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return empty


def save_state(home, new):
    write_private(Path(home) / "versions" / "state.json", json.dumps(new, indent=2).encode())


def verify_installed(folder, key):
    """Is the installed copy still exactly what was signed? Raises if not."""
    folder = Path(folder)
    changed = UpdateError("The installed update has been changed or damaged.")
    try:
        manifest = _manifest((folder / "update.json").read_bytes(),
                             (folder / "signature").read_bytes(), key)
        found = {p.relative_to(folder).as_posix() for p in (folder / "nova").rglob("*")
                 if not p.is_dir()}
        if found != set(manifest["files"]):  # an extra file could be run too
            raise changed
        for name, digest in manifest["files"].items():
            path = folder / name
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise changed
    except OSError:
        raise changed
    return manifest


def install(path, home, key, running=__version__):
    """Check an update and put it in place. It takes effect when NOVA restarts."""
    manifest, raw, signature, files = read(path, key)
    version = manifest["version"]
    if number(version) <= number(running):
        raise UpdateError("You already have version %s. NOVA won't install an older or the "
                          "same version." % running, 409)
    if int(manifest["data_version"]) > DATA_VERSION + 1:
        raise UpdateError("This update is too far ahead. Install the versions in between.", 409)
    versions = Path(home) / "versions"
    folder, partial = versions / version, versions / (version + ".partial")
    shutil.rmtree(str(partial), ignore_errors=True)
    try:
        write_private(partial / "update.json", raw)
        write_private(partial / "signature", signature)
        for name, content in files.items():
            write_private(partial / name, content)
        verify_installed(partial, key)
        shutil.rmtree(str(folder), ignore_errors=True)
        os.rename(str(partial), str(folder))
    except OSError as err:
        raise UpdateError("The update could not be saved (%s). Nothing changed." % err.strerror, 500)
    finally:
        shutil.rmtree(str(partial), ignore_errors=True)
    before = state(home)
    # The way back is the last version that actually ran. One installed but never started
    # does not count, or installing twice would lose it.
    never_ran = before["status"] == "new" and before["current"] != running
    fallback = before["previous"] if never_ran else before["current"]
    save_state(home, {"current": version, "previous": fallback, "status": "new", "note": ""})
    return version


def go_back(home, note="You went back to the previous version."):
    now = state(home)
    if now["current"] is None:
        raise UpdateError("There is no update to undo.", 409)
    save_state(home, {"current": now["previous"], "previous": None, "status": "ok", "note": note})


def confirm(home):
    """Called once NOVA is up: this version works."""
    now = state(home)
    if now["status"] == "starting":
        save_state(home, dict(now, status="ok"))


def choose(home, bundled, key, bundled_version=__version__):
    """The program folder to start. Anything doubtful falls back to an earlier one."""
    for _ in range(3):
        now = state(home)
        if now["current"] is None:
            return Path(bundled)
        try:
            if number(now["current"]) <= number(bundled_version):
                save_state(home, {"current": None, "previous": None, "status": "ok", "note": ""})
                continue  # a newer app was installed over it
            if now["status"] == "starting":
                raise UpdateError("Version %s did not start properly." % now["current"])
            folder = Path(home) / "versions" / now["current"]
            verify_installed(folder, key)
        except UpdateError as err:
            go_back(home, "%s NOVA went back to the earlier version." % err)
            continue
        if now["status"] == "new":
            save_state(home, dict(now, status="starting"))
        return folder
    return Path(bundled)


def available(folder, key, running=__version__):
    """Updates found in a folder you chose, newest first."""
    found = []
    for path in sorted(Path(folder).glob("*" + SUFFIX))[:50]:
        item = {"file": path.name, "path": str(path), "version": "", "newer": False, "problem": ""}
        try:
            item["version"] = read(path, key)[0]["version"]
            item["newer"] = number(item["version"]) > number(running)
        except UpdateError as err:
            item["problem"] = str(err)
        found.append(item)
    return sorted(found, key=lambda i: number(i["version"]) if i["version"] else (0,), reverse=True)
