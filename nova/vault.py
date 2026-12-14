"""Encryption of your live data on disk, once you turn it on.

Chats, tasks, memories, workspace names, automation definitions, inbox choices, tool
history and the search key are encrypted with your master key (see auth.py). The document
search index is kept in memory only and rebuilt from your folders after you unlock.

The key is held in memory from the first time you unlock until NOVA stops, so reminders
and automations can work. After a restart nothing can be read until you sign in.

Turning it on or off converts one file at a time, checks each, and can be interrupted:
a file is readable whether or not it has been converted yet.
"""
import os
import re
import threading
from pathlib import Path

from .auth import MAGIC, seal, subkey, unseal, write_private

FLAG = "encryption.json"
CHAT = re.compile(r"[0-9a-f]{32}\.json")
FILES = ("tasks/tasks.json", "memory/memory.json", "inbox.json", "tavily.key", "openai.key", "gtasks.json", "gcalendar.json", "mcp-history.json",
         "brain/workspaces.json", "automations/workflows.json")
_keys = {}  # data folder -> master key. In memory only.
_lock = threading.RLock()


class Locked(Exception):
    code = 423

    def __init__(self):
        super().__init__("NOVA is locked. Enter your passcode.")


def is_on(data):
    return (Path(data) / FLAG).is_file()


def locked(data):
    return is_on(data) and os.path.realpath(str(data)) not in _keys


def root_of(path):
    """The encrypted data folder this path belongs to, or None."""
    path = Path(path)
    for folder in [path] + list(path.parents)[:5]:
        if (folder / FLAG).is_file():
            return folder
    return None


def _key(root, key=None):
    found = key or _keys.get(os.path.realpath(str(root)))
    if not found:
        raise Locked()
    return subkey(found, "live data")


def _context(root, path):
    # Tied to its own name, so one encrypted file cannot be passed off as another.
    return "data " + Path(path).relative_to(root).as_posix()


def read(path, key=None):
    """The file's contents, decrypted if need be."""
    raw = Path(path).read_bytes()
    if not raw.startswith(MAGIC):
        return raw
    root = root_of(path)
    if root is None:
        raise Locked()
    return unseal(_key(root, key), raw, _context(root, path))


def read_text(path):
    return read(path).decode("utf-8")


def write(path, data):
    """Save, encrypted if this data folder has encryption on."""
    root = root_of(path)
    if root is not None:
        data = seal(_key(root), data, _context(root, path))
    write_private(Path(path), data)


def sensitive_files(data):
    data = Path(data)
    found = [p for p in data.glob("*.json") if CHAT.fullmatch(p.name)]
    found += [data / name for name in FILES]
    return [p for p in found if p.is_file() and not p.is_symlink()]


def _brains(data):
    brain = Path(data) / "brain"
    return [brain] + sorted(p for p in (brain / "workspaces").glob("*") if p.is_dir())


def _encrypt_all(data):
    from . import knowledge
    for path in sensitive_files(data):
        raw = path.read_bytes()
        if raw.startswith(MAGIC):
            continue
        sealed = seal(_key(data), raw, _context(data, path))
        if unseal(_key(data), sealed, _context(data, path)) != raw:
            raise OSError("A file did not encrypt correctly; it was left as it was.")
        write_private(path, sealed)
    for folder in _brains(data):
        knowledge.seal_index(folder)


def unlock(data, key):
    """Called when you sign in. Also encrypts anything that arrived unencrypted, such as
    a restored backup."""
    if not key:
        return
    with _lock:
        _keys[os.path.realpath(str(data))] = key
        if is_on(data):
            _encrypt_all(Path(data))


def seal_staged(staged, key):
    """Encrypt a restore while it is being prepared, so it never waits on disk unencrypted.
    Each file is tied to its place inside the folder, so it still opens once moved."""
    flag = Path(staged) / FLAG
    write_private(flag, b'{"version": 1}')
    try:
        unlock(staged, key)
    finally:
        forget(staged)
        flag.unlink()


def forget(data):
    _keys.pop(os.path.realpath(str(data)), None)


def enable(data, key):
    with _lock:
        # The marker goes first, so anything saved from now on is encrypted.
        write_private(Path(data) / FLAG, b'{"version": 1}')
        unlock(data, key)


def disable(data, key):
    """Back to ordinary files: the way back if you need it."""
    from . import knowledge
    data = Path(data)
    with _lock:
        _keys[os.path.realpath(str(data))] = key
        for path in sensitive_files(data):
            if path.read_bytes().startswith(MAGIC):
                write_private(path, read(path))
        saved = [(folder, knowledge.sealed_folders(folder)) for folder in _brains(data)]
        (data / FLAG).unlink()
        for folder, folders in saved:
            knowledge.unseal_index(folder, folders)
