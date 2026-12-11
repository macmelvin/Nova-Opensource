"""Copy data from a NOVA folder you used before into the installed app.

The old folder is only read, never changed. The data is first copied to a backup and
checked file by file, then copied again into place at the next start. You can undo it.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from . import platforms
from .auth import Auth, AuthError, write_private
from .device import _lock_file

CHAT = re.compile(r"[0-9a-f]{32}\.json")
SKIP = {"nova.lock", "scheduler.lock", ".DS_Store"}
MAX_BYTES = 5 * 1024 ** 3


class MigrationError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _source(text, home):
    """The data folder to copy from. Accepts the NOVA folder or its data folder."""
    if not isinstance(text, str) or not text.strip():
        raise MigrationError("Choose your old NOVA folder.")
    path = Path(os.path.expanduser(text.strip()))
    if not path.is_absolute() or not path.is_dir():
        raise MigrationError("That folder does not exist.")
    path = Path(os.path.realpath(str(path)))
    if (path / "data").is_dir() and not (path / "auth.json").exists():
        path = path / "data"
    if platforms.overlaps(str(path), os.path.realpath(str(home))):
        raise MigrationError("That is where this NOVA already keeps its data.")
    marks = [path / "auth.json", path / "tasks" / "tasks.json", path / "memory" / "memory.json"]
    if not any(m.is_file() for m in marks) and not any(CHAT.fullmatch(p.name) for p in path.glob("*.json")):
        raise MigrationError("No NOVA data was found there.")
    return path


def _in_use(source):
    lock = source / "nova.lock"
    if not lock.exists():
        return False
    handle = os.open(str(lock), os.O_RDWR)
    try:
        _lock_file(handle)
        return False
    except OSError:
        return True
    finally:
        os.close(handle)


def listing(folder):
    """{relative path: fingerprint} for every file. Links are not followed or copied."""
    found, total = {}, 0
    for here, directories, names in os.walk(str(folder)):
        directories[:] = [d for d in directories if not os.path.islink(os.path.join(here, d))]
        for name in names:
            path = Path(here) / name
            if name in SKIP or name.endswith(".tmp") or path.is_symlink() or not path.is_file():
                continue
            total += path.stat().st_size
            if total > MAX_BYTES:
                raise MigrationError("That data is over 5 GB. Use a backup instead.")
            digest = hashlib.sha256()
            with open(str(path), "rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
            found[path.relative_to(folder).as_posix()] = digest.hexdigest()
    return found


def _copy(source, target, expected):
    for name in expected:
        write_private(target / name, (source / name).read_bytes())
    if listing(target) != expected:
        raise MigrationError("The copy did not match the original. Nothing was changed.", 500)


def is_empty(data):
    """Has this NOVA nothing of yours yet? Only then may data be copied in."""
    data = Path(data)
    if any(CHAT.fullmatch(p.name) for p in data.glob("*.json")):
        return False
    for name, field in (("tasks/tasks.json", "tasks"), ("memory/memory.json", "items")):
        try:
            saved = json.loads((data / name).read_text(encoding="utf-8"))
            if saved if isinstance(saved, list) else saved.get(field):
                return False
        except OSError:
            pass
        except (ValueError, AttributeError):
            return False
    return not any((data / "brain").rglob("*.vault")) and not (data / "automations" / "workflows.json").exists()


def inspect(text, home):
    """What would be copied. Reads only."""
    source = _source(text, home)
    files = listing(source)
    return {"folder": str(source), "files": len(files),
            "bytes": sum((source / n).stat().st_size for n in files),
            "chats": sum(bool(CHAT.fullmatch(n)) for n in files),
            "passcode": "auth.json" in files, "in_use": _in_use(source)}


def prepare(text, home, data, passcode, approved):
    """Make the verified backup and the new copy. Applied at the next start."""
    home, data = Path(home), Path(data)
    if approved is not True:
        raise MigrationError("Tick the box to approve copying your data.", 403)
    source = _source(text, home)
    if _in_use(source):
        raise MigrationError("The old NOVA is still running. Quit it first.", 409)
    if not is_empty(data):
        raise MigrationError("This NOVA already has data of its own, so nothing is copied over it.", 409)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    work = home / "migration"
    kept, staging = work / ("backup-" + stamp), work / "staging"
    shutil.rmtree(str(staging), ignore_errors=True)
    try:
        expected = listing(source)
        _copy(source, kept, expected)
        if listing(source) != expected:
            raise MigrationError("Your old data changed while it was being copied. Quit the old "
                                 "NOVA and try again.", 409)
        _copy(kept, staging, expected)
        if "auth.json" in expected:  # prove it is yours; checked on the copy
            authority = Auth(staging)
            try:
                authority.logout(authority.login(passcode))
            except AuthError as err:
                raise MigrationError("%s (Use the passcode of the old NOVA.)" % err, 403)
    except BaseException:
        shutil.rmtree(str(staging), ignore_errors=True)
        shutil.rmtree(str(kept), ignore_errors=True)
        raise
    write_private(work / "pending.json", json.dumps(
        {"action": "apply", "stamp": stamp, "backup": str(kept), "source": str(source)}).encode())
    return {"files": len(expected), "backup": str(kept)}


def last(home):
    try:
        return json.loads((Path(home) / "migration" / "last.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pending(home):
    try:
        return json.loads((Path(home) / "migration" / "pending.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def request_undo(home):
    done = last(home)
    if not done:
        raise MigrationError("There is nothing to undo.", 409)
    write_private(Path(home) / "migration" / "pending.json",
                  json.dumps(dict(done, action="undo")).encode())


def apply_pending(home, data):
    """At start-up, before anything opens the files. Safe to repeat if cut off."""
    home, data = Path(home), Path(data)
    plan = pending(home)
    if not plan:
        return None
    work = home / "migration"
    replaced = work / ("empty-before-" + plan["stamp"])
    if plan["action"] == "apply":
        staging = work / "staging"
        if staging.is_dir():
            if data.exists() and not replaced.exists():
                os.rename(str(data), str(replaced))
            os.rename(str(staging), str(data))
        write_private(work / "last.json", json.dumps(plan).encode())
        message = "Your earlier NOVA data has been copied in. The old folder was not changed."
    else:
        undone = work / ("undone-" + plan["stamp"])
        if not undone.exists() and data.exists():
            os.rename(str(data), str(undone))
        if replaced.is_dir() and not data.exists():
            os.rename(str(replaced), str(data))
        (work / "last.json").unlink()
        message = "The copied data was set aside. NOVA is as it was before."
    (work / "pending.json").unlink()
    return message
