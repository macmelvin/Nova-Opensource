"""Second Brain: your own notes, tags, pictures, PDFs and short videos, kept on this computer.

Nothing here is sent to the AI, and nothing in a file is ever opened or run. Files are checked by what is
really inside them (never by their name), and they are encrypted with the rest of NOVA's data when encryption is on.
"""
import json
import re
import threading
import uuid
from pathlib import Path

from . import vault, wamedia
from .when import now_sg

MAX_FILE = 20 * 1024 * 1024
MAX_ITEMS = 2000
MAX_TEXT = 4000
FILE_KINDS = ("image", "video", "document")
TYPES = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp",
         "mp4": "video/mp4", "mov": "video/quicktime", "pdf": "application/pdf"}


class SecondBrainError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def clean_tags(value):
    """Tags as a short, lower-case list. Commas or spaces separate them."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    found = []
    for tag in [piece for part in value for piece in re.split(r"[,\s]+", str(part))]:
        tag = re.sub(r"[^\w-]", "", str(tag).strip().lower().lstrip("#"))[:30]
        if tag and tag not in found:
            found.append(tag)
    return found[:12]


class SecondBrain:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "second.json"
        self.files = self.directory / "second-files"
        self._lock = threading.RLock()

    def _load(self):
        try:
            data = json.loads(vault.read_text(self.path))
            return list(data["items"])
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError, vault.Locked):
            raise SecondBrainError("The Second Brain file is damaged.", 500)

    def _save(self, items):
        vault.write(self.path, json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=1).encode())

    def list(self, query="", tag=""):
        """Newest first, pinned ones on top. Search looks at text, tags and file names."""
        with self._lock:
            items = self._load()
        words = [w for w in re.split(r"\s+", str(query or "").casefold()) if w]
        tag = clean_tags(tag)[0] if clean_tags(tag) else ""
        shown = []
        for item in items:
            haystack = " ".join([item["text"], " ".join(item["tags"]), " ".join(f["name"] for f in item["files"])]).casefold()
            if words and not all(w in haystack for w in words):
                continue
            if tag and tag not in item["tags"]:
                continue
            shown.append(item)
        shown.sort(key=lambda i: i["created"], reverse=True)
        shown.sort(key=lambda i: not i["pinned"])
        tags = sorted({t for i in items for t in i["tags"]})
        return {"items": shown, "tags": tags, "total": len(items)}

    def add(self, text, tags=None):
        text = str(text or "").strip()
        if not 0 < len(text) <= MAX_TEXT:
            raise SecondBrainError("Write up to %d characters." % MAX_TEXT)
        with self._lock:
            items = self._load()
            if len(items) >= MAX_ITEMS:
                raise SecondBrainError("The Second Brain is full. Delete some entries first.", 409)
            stamp = now_sg().isoformat(timespec="seconds")
            item = {"id": uuid.uuid4().hex, "text": text, "tags": clean_tags(tags), "pinned": False,
                    "created": stamp, "updated": stamp, "files": []}
            items.append(item)
            self._save(items)
            return item

    def update(self, item_id, fields):
        with self._lock:
            items = self._load()
            item = self._find(items, item_id)
            if "text" in fields:
                text = str(fields["text"] or "").strip()
                if not 0 < len(text) <= MAX_TEXT:
                    raise SecondBrainError("Write up to %d characters." % MAX_TEXT)
                item["text"] = text
            if "tags" in fields:
                item["tags"] = clean_tags(fields["tags"])
            if "pinned" in fields:
                item["pinned"] = fields["pinned"] is True
            item["updated"] = now_sg().isoformat(timespec="seconds")
            self._save(items)
            return item

    def delete(self, item_id):
        with self._lock:
            items = self._load()
            item = self._find(items, item_id)
            for stored in item["files"]:
                self._unlink(item_id, stored["id"])
            self._save([i for i in items if i["id"] != item_id])

    def add_file(self, item_id, name, data):
        """A picture, PDF or short video. Its real type is checked from the contents, never the name."""
        if not data or len(data) > MAX_FILE:
            raise SecondBrainError("Choose a file up to 20 MB.", 413)
        kind, ext = wamedia.sniff(data)
        if kind not in FILE_KINDS or (kind == "document" and ext != "pdf"):
            raise SecondBrainError("You can keep pictures, PDFs and short videos here.", 415)
        if kind == "image" and ext not in TYPES:
            raise SecondBrainError("That picture type is not supported here. Save it as JPG or PNG.", 415)
        if kind == "video" and ext not in TYPES:
            raise SecondBrainError("That video type is not supported here. Use MP4 or MOV.", 415)
        label = re.sub(r"[^\w .()+-]", "", str(name or ""))[:80].strip() or kind
        with self._lock:
            items = self._load()
            item = self._find(items, item_id)
            if len(item["files"]) >= 10:
                raise SecondBrainError("An entry can hold up to 10 files.", 409)
            file_id = uuid.uuid4().hex
            self.files.mkdir(mode=0o700, parents=True, exist_ok=True)
            vault.write(self._path(item_id, file_id), data)
            stored = {"id": file_id, "name": label, "kind": kind, "ext": ext, "size": len(data)}
            item["files"].append(stored)
            item["updated"] = now_sg().isoformat(timespec="seconds")
            self._save(items)
            return stored

    def delete_file(self, item_id, file_id):
        with self._lock:
            items = self._load()
            item = self._find(items, item_id)
            if file_id not in [f["id"] for f in item["files"]]:
                raise SecondBrainError("That file is not in this entry.", 404)
            item["files"] = [f for f in item["files"] if f["id"] != file_id]
            self._unlink(item_id, file_id)
            self._save(items)

    def file(self, item_id, file_id):
        """(bytes, content type, file name) for one stored file."""
        with self._lock:
            items = self._load()
            item = self._find(items, item_id)
            stored = next((f for f in item["files"] if f["id"] == file_id), None)
            if not stored:
                raise SecondBrainError("That file is not in this entry.", 404)
        return vault.read(self._path(item_id, file_id)), TYPES[stored["ext"]], stored["name"]

    def _path(self, item_id, file_id):
        if not (re.fullmatch(r"[0-9a-f]{32}", item_id) and re.fullmatch(r"[0-9a-f]{32}", file_id)):
            raise SecondBrainError("Not found.", 404)
        return self.files / ("%s-%s.bin" % (item_id, file_id))

    def _unlink(self, item_id, file_id):
        try:
            self._path(item_id, file_id).unlink()
        except OSError:
            pass

    @staticmethod
    def _find(items, item_id):
        for item in items:
            if item["id"] == item_id:
                return item
        raise SecondBrainError("That entry is gone.", 404)
