"""Encrypted backups, and restoring them safely.

A backup is one encrypted file, written to a folder you choose (a OneDrive folder is fine:
OneDrive then uploads it). NOVA's live data never goes into that folder.

It opens only with your recovery key, which is shown once when you set backups up. This
computer keeps a copy locked with your passcode, so scheduled backups can run after you
have signed in. Passwords, API keys, paired devices and AI models are never included.

Restoring unpacks into a staging folder first. It is applied only when you say so and
NOVA restarts; what you had is kept, so you can go back.
"""
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import struct
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from . import config, knowledge, platforms
from . import vault
from .auth import AuthError, seal, subkey, unseal, write_private
from .device import Device, _lock_file
from .studio import device_mark
from .when import now_sg

MAGIC = b"NOVABAK\n"
BINARY = getattr(os, "O_BINARY", 0)  # Windows would otherwise rewrite line endings
FORMAT = 1
SUFFIX = ".novabak"
NAME = re.compile(r"nova-backup-\d{8}-\d{6}-[0-9a-f]{6}\.novabak")
CHUNK = 1024 * 1024
MAX_DOCUMENT = 50 * 1024 * 1024
MAX_DOCUMENTS = 2 * 1024 ** 3
MAX_UNPACKED = 4 * 1024 ** 3
SCHEDULES = ("off", "daily", "weekly")
CHAT = re.compile(r"[0-9a-f]{32}\.json")
ID = r"[A-Za-z0-9_-]{1,80}"
# Everything a backup may contain. A restore refuses any other name.
CONTENTS = re.compile("|".join([
    r"chats/[0-9a-f]{32}\.json", r"tasks/(tasks|briefing)\.json", r"memory/memory\.json",
    r"brain/workspaces\.json", r"notes/%s/%s\.json" % (ID, ID),
    r"automations/(workflows|runs)\.json", r"automations/outputs/[0-9a-f]{12}\.json",
    r"inbox\.json", r"mcp\.json", r"connections\.json", r"health\.json",
    r"(mail|whatsapp)/%s\.json" % ID,
    r"documents/%s/\d{1,3}/[^\0]{1,400}" % ID]))
# What a restore replaces. Everything else (your passcode, keys, backup settings) stays.
REPLACED = ["tasks", "memory", "brain", "automations", "inbox.json", "mcp.json", "mcp-history.json",
            "connections.json", "health.json", "device.json", "remote"]
MESSAGES = ["mail", "whatsapp"]
SECRETISH = re.compile(r"(?i)(key|token|secret|passw|bearer|authorization)")


class BackupError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


# --- the recovery key ---------------------------------------------------------
def key_text(key):
    code = base64.b32encode(key + hashlib.sha256(key).digest()[:3]).decode().rstrip("=")
    return "-".join(code[i:i + 4] for i in range(0, len(code), 4))


def key_bytes(text):
    code = re.sub(r"[^A-Z2-7]", "", str(text).upper())
    try:
        raw = base64.b32decode(code + "=" * (-len(code) % 8))
    except ValueError:
        raw = b""
    if len(raw) != 35 or hashlib.sha256(raw[:32]).digest()[:3] != raw[32:]:
        raise BackupError("That recovery key is not complete or has a typing mistake.")
    return raw[:32]


def key_id(key):
    return subkey(key, "backup key id").hex()[:16]


# --- the file format ------------------------------------------------------------
# MAGIC, header length, header (readable), then encrypted pieces. Each piece is tied to the
# header, its position and whether it is the last, so nothing can be cut off or reordered.
class Encryptor(io.RawIOBase):
    def __init__(self, handle, key, header):
        self.handle, self.buffer, self.index = handle, bytearray(), 0
        text = json.dumps(header).encode()
        self.key = subkey(key, "backup file " + header["salt"])
        self.mark = hashlib.sha256(text).hexdigest()
        handle.write(MAGIC + struct.pack(">I", len(text)) + text)

    def writable(self):
        return True

    def write(self, data):
        self.buffer += data
        while len(self.buffer) > CHUNK:
            self._piece(bytes(self.buffer[:CHUNK]), False)
            del self.buffer[:CHUNK]
        return len(data)

    def _piece(self, data, last):
        sealed = seal(self.key, data, "backup %s %d %d" % (self.mark, self.index, last))
        self.handle.write(struct.pack(">IB", len(sealed), last) + sealed)
        self.index += 1

    def finish(self):
        self._piece(bytes(self.buffer), True)


def read_header(handle):
    damaged = BackupError("This is not a NOVA backup, or it is damaged.")
    if handle.read(len(MAGIC)) != MAGIC:
        raise damaged
    try:
        size = struct.unpack(">I", handle.read(4))[0]
        assert 0 < size < 4096
        text = handle.read(size)
        header = json.loads(text)
        number = int(header["format"])
        assert isinstance(header["salt"], str) and isinstance(header["key_id"], str)
    except (struct.error, ValueError, KeyError, TypeError, AssertionError):
        raise damaged
    if number > FORMAT:
        raise BackupError("This backup was made by a newer NOVA. Update NOVA, then restore it.")
    if number != FORMAT:
        raise damaged
    return header, text


def decrypt(path, key, out):
    """Write the archive inside `path` to the open file `out`, checking every piece."""
    damaged = BackupError("This backup is damaged or incomplete. Try an earlier one.")
    with open(str(path), "rb") as handle:
        header, text = read_header(handle)
        if header["key_id"] != key_id(key):
            raise BackupError("That recovery key does not open this backup.", 403)
        file_key = subkey(key, "backup file " + header["salt"])
        mark, index = hashlib.sha256(text).hexdigest(), 0
        while True:
            start = handle.read(5)
            if len(start) != 5:
                raise damaged
            size, last = struct.unpack(">IB", start)
            if size > CHUNK + 1024:
                raise damaged
            sealed = handle.read(size)
            try:
                out.write(unseal(file_key, sealed, "backup %s %d %d" % (mark, index, last)))
            except AuthError:
                raise damaged
            index += 1
            if last:
                if handle.read(1):
                    raise damaged
                return header


def check_archive(archive):
    """Open the zip and confirm every file matches the list made when it was written."""
    damaged = BackupError("This backup is damaged or incomplete. Try an earlier one.")
    try:
        names = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        listed = manifest["files"]
        if int(manifest["data_version"]) > FORMAT:
            raise BackupError("This backup was made by a newer NOVA. Update NOVA, then restore it.")
        if sorted(listed) != sorted(n for n in names if n != "manifest.json") \
                or len(names) != len(set(names)):
            raise damaged
        if sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED:
            raise BackupError("This backup is too large to restore.")
        for name, digest in listed.items():
            if not CONTENTS.fullmatch(name) or ".." in name.split("/") or "\\" in name:
                raise damaged
            found = hashlib.sha256()
            with archive.open(name) as member:
                for block in iter(lambda: member.read(CHUNK), b""):
                    found.update(block)
            if found.hexdigest() != digest:
                raise damaged
    except (KeyError, ValueError, TypeError, AttributeError, zipfile.BadZipFile, OSError):
        raise damaged
    return manifest


# --- places -------------------------------------------------------------------
def in_onedrive(path):
    real = os.path.realpath(str(path))
    if any(platforms.inside(real, os.path.realpath(root)) for root in platforms.onedrive_roots()):
        return True
    return any(part == "OneDrive" or part.startswith(("OneDrive-", "OneDrive - "))
               for part in Path(real).parts)


def _inside(child, parent):
    return platforms.inside(os.path.realpath(str(child)), os.path.realpath(str(parent)))


# --- collecting what to back up ---------------------------------------------------
def _vault(path, key, context):
    return unseal(key, path.read_bytes(), context)


def _sources(data):
    """[(name in the backup, file, how to read it)] for the data that exists now."""
    found = []

    def plain(name, path):
        if path.is_file() and not path.is_symlink():
            found.append((name, path, lambda master, p: vault.read(p, master)))

    def locked(name, path, opener):
        if path.is_file() and not path.is_symlink():
            found.append((name, path, opener))

    for path in sorted(data.glob("*.json")):
        if CHAT.fullmatch(path.name):
            plain("chats/" + path.name, path)
    plain("tasks/tasks.json", data / "tasks" / "tasks.json")
    plain("tasks/briefing.json", data / "tasks" / "briefing.json")
    plain("memory/memory.json", data / "memory" / "memory.json")
    plain("brain/workspaces.json", data / "brain" / "workspaces.json")
    for path in sorted((data / "brain" / "workspaces").glob("*/notes/*.vault")):
        workspace, note = path.parent.parent.name, path.stem
        locked("notes/%s/%s.json" % (workspace, note), path,
               lambda m, p, w=workspace, n=note: _vault(p, m, "note %s %s" % (w, n)))
    plain("automations/workflows.json", data / "automations" / "workflows.json")
    # Only the history: which automations are switched on is never carried over.
    locked("automations/runs.json", data / "automations" / "local.json",
           lambda m, p: json.dumps(json.loads(p.read_bytes()).get("runs", [])).encode())
    for path in sorted((data / "automations" / "outputs").glob("*.vault")):
        locked("automations/outputs/%s.json" % path.stem, path,
               lambda m, p: _vault(p, m, "automation " + p.stem))
    plain("inbox.json", data / "inbox.json")
    plain("health.json", data / "health.json")
    plain("connections.json", data / "connections.json")
    locked("mcp.json", data / "mcp.json", lambda m, p: _without_secrets(p.read_bytes()))
    return found


def _without_secrets(raw):
    """MCP settings name their secrets (kept in the Keychain). Drop any typed into a command."""
    saved = json.loads(raw)
    for server in saved.get("servers", {}).values():
        args, hide = [], False
        for arg in server.get("args", []):
            arg = str(arg)
            if hide or (SECRETISH.search(arg) and ("=" in arg or ":" in arg)):
                args.append("REMOVED")
            else:
                args.append(arg)
            hide = bool(SECRETISH.search(arg)) and arg.startswith("-") and "=" not in arg
        server["args"] = args
        server.pop("env", None)
    return json.dumps(saved).encode()


def _message_sources(data):
    found = []
    for kind in MESSAGES:
        for path in sorted((data / kind).glob("*.vault")):
            context = "%s:%s" % (kind, path.stem)
            found.append(("%s/%s.json" % (kind, path.stem), path,
                          lambda m, p, c=context: _vault(p, subkey(m, c), c)))
    return found


def collect(data, master, messages):
    """{name: bytes}, all from the same moment: if anything changes while reading, start again."""
    def look():
        sources = _sources(data) + (_message_sources(data) if messages else [])
        stamps = []
        for name, path, _ in sources:
            stat = path.stat()
            stamps.append((name, stat.st_mtime_ns, stat.st_size))
        return sources, stamps

    for _ in range(5):
        try:
            sources, before = look()
            files = {name: read(master, path) for name, path, read in sources}
            if look()[1] == before:
                return files
        except FileNotFoundError:
            pass
        except (AuthError, ValueError, OSError, vault.Locked) as err:
            raise BackupError("A data file could not be read, so nothing was backed up (%s)."
                              % type(err).__name__, 500)
        time.sleep(0.5)
    raise BackupError("Your data kept changing while it was being read. Try again in a moment.", 409)


def brain_folders(data):
    """{workspace: [folders added to AI Brain]}, read without touching the index."""
    found = {}
    indexes = [("personal", data / "brain" / "index.db")] + [
        (p.parent.name, p) for p in sorted((data / "brain" / "workspaces").glob("*/index.db"))]
    for sealed in [data / "brain" / knowledge.SEALED] + sorted(
            (data / "brain" / "workspaces").glob("*/" + knowledge.SEALED)):
        workspace = "personal" if sealed.parent.name == "brain" else sealed.parent.name
        if sealed.is_file():
            found.setdefault(workspace, []).extend(f[0] for f in knowledge.sealed_folders(sealed.parent))
    for workspace, path in indexes:
        if not path.is_file():
            continue
        db = sqlite3.connect(str(path), timeout=10)
        try:
            folders = [row[0] for row in db.execute("SELECT path FROM folders ORDER BY path")]
        except sqlite3.Error:
            folders = []
        finally:
            db.close()
        if folders:
            found.setdefault(workspace, []).extend(folders)
    return found


def documents(folders):
    """(name in the backup, file) for original documents of the kinds AI Brain reads."""
    total = 0
    for workspace, paths in folders.items():
        for number, root in enumerate(paths):
            for here, directories, names in os.walk(root, followlinks=False):
                directories[:] = [d for d in directories if not d.startswith(".")]
                for name in sorted(names):
                    path = Path(here) / name
                    if name.startswith(".") or path.is_symlink() or "\\" in name \
                            or path.suffix.lower() not in knowledge.SUFFIXES:
                        continue
                    try:
                        size = path.stat().st_size
                    except OSError:
                        continue
                    if size > MAX_DOCUMENT:
                        continue
                    total += size
                    if total > MAX_DOCUMENTS:
                        raise BackupError("Your documents are over 2 GB. Back them up separately "
                                          "and untick documents.")
                    relative = path.relative_to(root).as_posix()
                    if len(relative) > 400:
                        continue
                    yield "documents/%s/%d/%s" % (workspace, number, relative), path


# --- backups ---------------------------------------------------------------------
class Backups:
    def __init__(self, data_dir, auth, device, notify=None, now=now_sg):
        self.data = Path(data_dir)
        self.directory = self.data / "backup"
        self.auth, self.device, self.now = auth, device, now
        self.notify = notify or (lambda *a: None)
        self.lock = threading.RLock()
        self.running = threading.Lock()

    # --- settings and key ------------------------------------------------------
    def settings(self):
        empty = {"folder": "", "schedule": "off", "time": "20:00", "keep": 10, "documents": False,
                 "messages": False, "confirmed": False, "history": [], "last_slot": "",
                 "installation": ""}
        try:
            saved = dict(empty, **json.loads((self.directory / "settings.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return empty
        # Settings copied from another computer never run there by themselves.
        if saved["installation"] != self.device.info()["id"]:
            return dict(saved, schedule="off", folder="")
        return saved

    def _save(self, settings):
        settings["installation"] = self.device.info()["id"]
        write_private(self.directory / "settings.json", json.dumps(settings, indent=2).encode())

    def _key(self, master):
        path = self.directory / "key.vault"
        if not path.exists():
            raise BackupError("Create your recovery key first.")
        try:
            return unseal(master, path.read_bytes(), "backup key")
        except AuthError:
            raise BackupError("The saved backup key cannot be opened. Create a new recovery key.", 500)

    def new_key(self, master):
        """Make a recovery key. It is returned once; backups start after you confirm it."""
        key = os.urandom(32)
        with self.lock:
            write_private(self.directory / "key.vault", seal(master, key, "backup key"))
            self._save(dict(self.settings(), confirmed=False))
        return key_text(key)

    def confirm_key(self, master, ending):
        expected = key_text(self._key(master)).split("-")[-1]
        if str(ending).strip().upper() != expected:
            raise BackupError("That does not match the end of your recovery key.")
        with self.lock:
            self._save(dict(self.settings(), confirmed=True))

    def reveal_key(self, master, passcode):
        self.auth.logout(self.auth.login(passcode))  # ask again: this opens every backup
        return key_text(self._key(master))

    def configure(self, folder, schedule, at, keep, include_documents, include_messages):
        if schedule not in SCHEDULES:
            raise BackupError("Choose off, daily or weekly.")
        if not isinstance(at, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
            raise BackupError("Choose a time as HH:MM.")
        if type(keep) is not int or not 1 <= keep <= 100:
            raise BackupError("Keep between 1 and 100 backups.")
        if type(include_documents) is not bool or type(include_messages) is not bool:
            raise BackupError("Choose what to include.")
        folder = self._check_folder(folder)
        with self.lock:
            saved = self.settings()
            if schedule != saved["schedule"] or at != saved["time"]:
                # A time already past today starts tomorrow.
                saved["last_slot"] = self._slot(at).isoformat()
            saved.update(folder=folder, schedule=schedule, time=at, keep=keep,
                         documents=include_documents, messages=include_messages)
            self._save(saved)

    def _check_folder(self, text):
        if not isinstance(text, str) or not text.strip():
            raise BackupError("Choose a folder for your backups.")
        path = os.path.expanduser(text.strip())
        if not os.path.isabs(path) or not os.path.isdir(path):
            raise BackupError("That folder does not exist.")
        path = os.path.realpath(path)
        if _inside(path, self.data) or _inside(self.data, path):
            raise BackupError("Choose a folder away from NOVA's own data.")
        return path

    # --- making a backup -----------------------------------------------------------
    def create(self, master, reason="manual"):
        """Write, verify, then report. Anything short of that is a failure."""
        if not self.running.acquire(blocking=False):
            raise BackupError("A backup is already running.", 409)
        started, partial = time.time(), None
        entry = {"id": secrets.token_hex(6), "time": self.now().strftime("%Y-%m-%d %H:%M"),
                 "reason": reason, "status": "failed", "file": "", "bytes": 0, "files": 0,
                 "seconds": 0, "error": "", "onedrive": False, "owner_saw_online": False}
        try:
            settings = self.settings()
            if not settings["confirmed"]:
                raise BackupError("Create your recovery key and confirm it first.")
            key = self._key(master)
            folder = Path(self._check_folder(settings["folder"]))
            if in_onedrive(self.data):
                raise BackupError("NOVA's live data is inside OneDrive. Move the NOVA folder out of "
                                  "OneDrive first: syncing live files can damage them.")
            entry["onedrive"] = in_onedrive(folder)
            for left in folder.glob("nova-backup-*.partial"):  # from an interrupted backup
                if time.time() - left.stat().st_mtime > 3600:
                    left.unlink()
            files = collect(self.data, master, settings["messages"])
            folders = brain_folders(self.data)
            name = "nova-backup-%s-%s%s" % (self.now().strftime("%Y%m%d-%H%M%S"), entry["id"][:6], SUFFIX)
            partial = folder / (name[:-len(SUFFIX)] + ".partial")
            header = {"format": FORMAT, "created": self.now().isoformat(timespec="seconds"),
                      "salt": secrets.token_hex(16), "key_id": key_id(key)}
            count = self._write(partial, key, header, files, folders, settings)
            self.verify(partial, key)
            os.replace(str(partial), str(folder / name))
            partial = None
            entry.update(status="ok", file=name, bytes=(folder / name).stat().st_size, files=count)
        except (BackupError, AuthError) as err:
            entry["error"] = str(err)
        except OSError as err:
            entry["error"] = "The backup could not be written: %s." % (err.strerror or type(err).__name__)
        except Exception as err:  # a bug must still be reported as a failed backup
            entry["error"] = "Unexpected problem (%s)." % type(err).__name__
        finally:
            if partial is not None:
                try:
                    partial.unlink()
                except OSError:
                    pass
            entry["seconds"] = round(time.time() - started, 1)
            try:
                self._record(entry)
            finally:
                self.running.release()
        if entry["status"] != "ok":
            self.notify("NOVA backup failed", "Your data was not backed up", "Open NOVA > Backup")
        return entry

    def _write(self, partial, key, header, files, folders, settings):
        digests = {}
        fd = os.open(str(partial), os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            stream = Encryptor(handle, key, header)
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, content in files.items():
                    archive.writestr(name, content)
                    digests[name] = hashlib.sha256(content).hexdigest()
                if settings["documents"]:
                    for name, path in documents(folders):
                        content = path.read_bytes()
                        archive.writestr(name, content)
                        digests[name] = hashlib.sha256(content).hexdigest()
                archive.writestr("manifest.json", json.dumps({
                    "data_version": FORMAT, "created": header["created"], "files": digests,
                    "documents": settings["documents"], "messages": settings["messages"],
                    "folders": folders}))
            stream.finish()
            handle.flush()
            os.fsync(handle.fileno())
        return len(digests)

    def _unpacked(self, path, key):
        """The decrypted archive, in a private temporary file that is removed afterwards."""
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self.directory / ("open-%s.tmp" % secrets.token_hex(6))
        fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                decrypt(path, key, out)
        except BaseException:
            temporary.unlink()
            raise
        return temporary

    def verify(self, path, key):
        temporary = self._unpacked(path, key)
        try:
            with zipfile.ZipFile(str(temporary)) as archive:
                return check_archive(archive)
        except zipfile.BadZipFile:
            raise BackupError("This backup is damaged or incomplete. Try an earlier one.")
        finally:
            temporary.unlink()

    def _record(self, entry):
        with self.lock:
            settings = self.settings()
            history = settings["history"] + [entry]
            if entry["status"] == "ok":
                history = self._prune(history, settings)
            settings["history"] = history[-200:]
            self._save(settings)

    def _prune(self, history, settings):
        """Delete only backups this installation made, beyond the number to keep."""
        good = [h for h in history if h["status"] == "ok" and not h.get("removed")]
        for old in good[:-settings["keep"]]:
            path = Path(settings["folder"]) / old["file"]
            if NAME.fullmatch(old["file"]):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    continue
                old["removed"] = True
        return history

    def saw_online(self, entry_id):
        """NOVA can't see whether OneDrive has uploaded a file. Only you can say."""
        with self.lock:
            settings = self.settings()
            for entry in settings["history"]:
                if entry["id"] == entry_id and entry["status"] == "ok" and entry["onedrive"]:
                    entry["owner_saw_online"] = True
                    self._save(settings)
                    return
        raise BackupError("Backup not found.", 404)

    # --- schedule --------------------------------------------------------------------
    def _slot(self, at):
        """The most recent moment the chosen time passed."""
        now = self.now()
        slot = now.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        return slot if slot <= now else slot - timedelta(days=1)

    def due(self):
        settings = self.settings()
        if settings["schedule"] == "off" or not settings["confirmed"]:
            return None
        slot = self._slot(settings["time"])
        if settings["last_slot"] and slot <= datetime.fromisoformat(settings["last_slot"]):
            return None
        if settings["schedule"] == "weekly":
            recent = (slot - timedelta(days=6)).strftime("%Y-%m-%d %H:%M")
            if any(h["status"] == "ok" and h["time"] > recent for h in settings["history"]):
                return None
        return slot

    def tick(self, master):
        """Run a due backup, if this is the computer in charge and you have signed in."""
        if master is None or not self.device.may_schedule():
            return None
        slot = self.due()
        if slot is None:
            return None
        with self.lock:
            self._save(dict(self.settings(), last_slot=slot.isoformat()))
        return self.create(master, "scheduled")

    # --- listing -----------------------------------------------------------------
    def available(self, folder=None):
        folder = self._check_folder(folder or self.settings()["folder"])
        found = []
        for path in sorted(Path(folder).glob("*" + SUFFIX), reverse=True)[:100]:
            try:
                with open(str(path), "rb") as handle:
                    created = str(read_header(handle)[0].get("created", ""))[:16].replace("T", " ")
                problem = ""
            except (BackupError, OSError) as err:
                created, problem = "", str(err)
            found.append({"file": path.name, "path": str(path), "created": created,
                          "bytes": path.stat().st_size, "problem": problem})
        return found

    def overview(self):
        settings = self.settings()
        good = [h for h in settings["history"] if h["status"] == "ok"]
        last = settings["history"][-1] if settings["history"] else None
        return {
            "settings": {k: settings[k] for k in
                         ("folder", "schedule", "time", "keep", "documents", "messages")},
            "has_key": (self.directory / "key.vault").exists(), "confirmed": settings["confirmed"],
            "onedrive": bool(settings["folder"]) and in_onedrive(settings["folder"]),
            "history": settings["history"][::-1][:30],
            "last_ok": good[-1] if good else None, "last": last,
            "staged": self._json("restore/staging/summary.json"),
            "pending": (self._json("restore/pending.json") or {}).get("action"),
            "restored": self._json("restore/last.json"),
            "result": self._json("restore/result.json"),
        }

    def _json(self, name):
        try:
            return json.loads((self.data / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    # --- restore: into staging first -------------------------------------------------
    def stage(self, master, path, recovery_key):
        """Check a backup and unpack it to one side. Nothing live is changed."""
        key = key_bytes(recovery_key)
        path = Path(os.path.expanduser(str(path).strip()))
        if not path.is_file():
            raise BackupError("That backup file does not exist.", 404)
        if not self.running.acquire(blocking=False):
            raise BackupError("A backup is already running.", 409)
        staging = self.data / "restore" / "staging"
        try:
            self.cancel()
            temporary = self._unpacked(path, key)
            try:
                with zipfile.ZipFile(str(temporary)) as archive:
                    manifest = check_archive(archive)
                    summary = self._unpack(archive, manifest, master, staging)
                if vault.is_on(self.data):
                    vault.seal_staged(staging / "data", master)
            except zipfile.BadZipFile:
                raise BackupError("This backup is damaged or incomplete. Try an earlier one.")
            finally:
                temporary.unlink()
            write_private(staging / "summary.json", json.dumps(summary).encode())
            return summary
        except BaseException:
            shutil.rmtree(str(staging), ignore_errors=True)
            raise
        finally:
            self.running.release()

    def _unpack(self, archive, manifest, master, staging):
        data = staging / "data"
        data.mkdir(mode=0o700, parents=True)
        counts = {"chats": 0, "notes": 0, "results": 0, "documents": 0, "tasks": 0, "memories": 0}

        def put(relative, content):
            write_private(data / relative, content)

        runs = []
        for name in manifest["files"]:
            content = archive.read(name)
            parts = name.split("/")
            if parts[0] == "chats":
                counts["chats"] += 1
                put(parts[1], content)
            elif parts[0] == "notes":
                counts["notes"] += 1
                workspace, note = parts[1], parts[2][:-5]
                put("brain/workspaces/%s/notes/%s.vault" % (workspace, note),
                    seal(master, content, "note %s %s" % (workspace, note)))
            elif name == "automations/runs.json":
                runs = json.loads(content)
            elif parts[:2] == ["automations", "outputs"]:
                counts["results"] += 1
                identifier = parts[2][:-5]
                put("automations/outputs/%s.vault" % identifier,
                    seal(master, content, "automation " + identifier))
            elif parts[0] in MESSAGES:
                context = "%s:%s" % (parts[0], parts[1][:-5])
                put("%s/%s.vault" % (parts[0], parts[1][:-5]), seal(subkey(master, context), content, context))
            elif parts[0] == "documents":
                counts["documents"] += 1
                # A Mac file name may not be legal on Windows, and must never name a drive.
                target = staging.joinpath(*[platforms.safe_filename(p) for p in parts])
                number = 1
                while target.exists():
                    number += 1
                    target = target.with_name("%d %s" % (number, platforms.safe_filename(parts[-1])))
                write_private(target, content)
            elif name == "tasks/briefing.json":
                put(name, json.dumps(dict(json.loads(content), enabled=False)).encode())
            elif name == "mcp.json":
                saved = json.loads(content)
                for server in saved.get("servers", {}).values():
                    server["enabled"] = False  # each must be approved again
                    server.pop("approved", None)
                put(name, json.dumps(saved).encode())
            elif name == "connections.json":
                saved = json.loads(content)
                for account in saved.get("mail") or []:
                    account["allow_send"] = False
                    account["allow_delete"] = False
                if saved.get("calendar"):
                    saved["calendar"]["allow_changes"] = False
                put(name, json.dumps(saved).encode())
            else:
                if name == "tasks/tasks.json":
                    counts["tasks"] = _count(content, "tasks")
                if name == "memory/memory.json":
                    counts["memories"] = _count(content, "items")
                put(name, content)
        # No automation is switched on: "state" is empty.
        put("automations/local.json",
            json.dumps({"device": device_mark(), "state": {}, "runs": runs}).encode())
        return {"created": manifest["created"][:16].replace("T", " "), "counts": counts,
                "messages": bool(manifest.get("messages")), "folders": manifest.get("folders", {})}

    def cancel(self):
        shutil.rmtree(str(self.data / "restore" / "staging"), ignore_errors=True)
        try:
            (self.data / "restore" / "pending.json").unlink()
        except FileNotFoundError:
            pass

    def request(self, action):
        """Apply or undo at the next start, when nothing is using the files."""
        if action == "apply" and not self._json("restore/staging/summary.json"):
            raise BackupError("Check a backup first.")
        if action == "rollback" and not self._json("restore/last.json"):
            raise BackupError("There is nothing to go back to.")
        write_private(self.data / "restore" / "pending.json", json.dumps({"action": action}).encode())

    def start(self, master, interval=60):
        def loop():
            while True:
                try:
                    self.tick(master())
                except Exception as err:  # keep trying; no details in the log
                    print("Backup check problem: %s" % type(err).__name__, flush=True)
                time.sleep(interval)

        threading.Thread(target=loop, daemon=True).start()


def _count(content, field):
    try:
        found = json.loads(content)
        return len(found if isinstance(found, list) else found[field])
    except (ValueError, KeyError, TypeError):
        return 0


# --- applying, at start-up ---------------------------------------------------------
def only_instance(data_dir):
    """An open lock if no other NOVA is using this data, else None."""
    Path(data_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = os.open(str(Path(data_dir) / "nova.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        _lock_file(handle)
    except OSError:
        os.close(handle)
        return None
    return handle


def _move(moves):
    """Renames, in order. Safe to run again if it was cut off half-way."""
    for source, target in moves:
        if os.path.lexists(source) and not os.path.lexists(target):
            Path(target).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.rename(source, target)


def _managed(directory, names):
    chats = [p.name for p in directory.glob("*.json") if CHAT.fullmatch(p.name)]
    return sorted(set(chats + [n for n in names if os.path.lexists(str(directory / n))]))


def apply_pending(data_dir):
    """Carry out a requested restore or rollback. Returns a message, or None."""
    data = Path(data_dir)
    restore = data / "restore"
    journal = restore / "journal.json"
    if not journal.exists():
        try:
            action = json.loads((restore / "pending.json").read_text(encoding="utf-8"))["action"]
        except (OSError, ValueError, KeyError):
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
        if action == "apply":
            staged = restore / "staging" / "data"
            try:
                summary = json.loads((restore / "staging" / "summary.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            # A new identity that runs nothing on a schedule until you say so.
            fresh = Device(data)._new(owner=False)
            write_private(staged / "device.json", json.dumps(fresh).encode())
            names = REPLACED + (MESSAGES if summary["messages"] else [])
            previous = restore / "previous" / stamp
            current = _managed(data, names)
            incoming = _managed(staged, names)
            moves = ([[str(data / n), str(previous / n)] for n in current]
                     + [[str(staged / n), str(data / n)] for n in incoming])
            if (restore / "staging" / "documents").is_dir():
                # Outside the data folder, so you can add them to AI Brain.
                beside = data.parent
                # The installed app keeps data under ~/Library, which AI Brain never reads.
                if platforms.blocked_folder(os.path.realpath(str(beside)),
                                            os.path.realpath(str(Path.home()))):
                    beside = Path.home() / "Documents"
                moves.append([str(restore / "staging" / "documents"),
                              str(beside / ("NOVA restored documents " + stamp))])
            plan = {"action": action, "moves": moves,
                    "last": {"previous": str(previous), "items": sorted(set(current + incoming)),
                             "time": now_sg().strftime("%Y-%m-%d %H:%M"), "from": summary["created"]}}
        else:
            try:
                last = json.loads((restore / "last.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            previous, undone = Path(last["previous"]), restore / "undone" / stamp
            names = [n for n in last["items"]]
            moves = ([[str(data / n), str(undone / n)] for n in _managed(data, names)]
                     + [[str(previous / n), str(data / n)] for n in _managed(previous, names)])
            plan = {"action": action, "moves": moves, "last": None}
        write_private(journal, json.dumps(plan).encode())
    plan = json.loads(journal.read_text(encoding="utf-8"))
    _move(plan["moves"])
    if plan["action"] == "apply":
        write_private(restore / "last.json", json.dumps(plan["last"]).encode())
        message = ("Restored. Automations, reminders and remote access are off until you turn "
                   "them back on.")
    else:
        (restore / "last.json").unlink()
        # Going back never reopens remote access by itself.
        remote = data / "remote" / "config.json"
        if remote.exists():
            saved = json.loads(remote.read_text(encoding="utf-8"))
            write_private(remote, json.dumps(dict(saved, enabled=False, pairing=None)).encode())
        message = "Went back to how things were before the restore."
    shutil.rmtree(str(restore / "staging"), ignore_errors=True)
    for name in ("pending.json", "journal.json"):
        try:
            (restore / name).unlink()
        except FileNotFoundError:
            pass
    write_private(restore / "result.json", json.dumps(
        {"message": message, "time": now_sg().strftime("%Y-%m-%d %H:%M")}).encode())
    return message


def handle(backups, master, operation, body):
    if operation == "overview":
        return backups.overview()
    if operation == "newkey":
        if (backups.directory / "key.vault").exists() and body.get("replace") is not True:
            raise BackupError("You already have a recovery key.", 409)
        return {"key": backups.new_key(master)}
    if operation == "confirmkey":
        backups.confirm_key(master, body.get("ending"))
    elif operation == "showkey":
        return {"key": backups.reveal_key(master, body.get("passcode"))}
    elif operation == "settings":
        backups.configure(body.get("folder"), body.get("schedule"), body.get("time"),
                          body.get("keep"), body.get("documents"), body.get("messages"))
    elif operation == "run":
        return backups.create(master)
    elif operation == "sawonline":
        backups.saw_online(body.get("id"))
    elif operation == "available":
        return {"backups": backups.available(body.get("folder") or None)}
    elif operation == "check":
        return backups.stage(master, body.get("path") or "", body.get("key"))
    elif operation == "apply":
        backups.request("apply")
    elif operation == "rollback":
        backups.request("rollback")
    elif operation == "cancel":
        backups.cancel()
    else:
        raise BackupError("Not found.", 404)
    return {"ok": True}
