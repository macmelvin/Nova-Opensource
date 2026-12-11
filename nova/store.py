"""Conversation storage: one JSON file per conversation, readable only by the owner."""
import json
import os
import re
import tempfile
import threading
import time
import uuid

_ID = re.compile(r"^[0-9a-f]{32}$")


def lock_down(*directories):
    """Make saved files readable by this user only. Changes permissions, never contents."""
    for directory in directories:
        if not os.path.isdir(str(directory)) or os.path.islink(str(directory)):
            continue
        for root, folders, files in os.walk(str(directory)):
            for path, mode in [(root, 0o700)] + [(os.path.join(root, f), 0o600) for f in files]:
                if not os.path.islink(path):
                    os.chmod(path, mode)


class Store:
    def __init__(self, directory):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)
        self._lock = threading.Lock()

    def _path(self, cid):
        if not _ID.match(cid or ""):
            return None
        return self.directory / (cid + ".json")

    def _read(self, path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write(self, conversation):
        # Write to a temporary file first so a crash cannot leave half a file.
        fd, tmp = tempfile.mkstemp(dir=str(self.directory), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(conversation, handle, ensure_ascii=False)
        os.replace(tmp, str(self._path(conversation["id"])))

    def create(self):
        now = time.time()
        conversation = {"id": uuid.uuid4().hex, "title": "New chat",
                        "created": now, "updated": now, "messages": []}
        with self._lock:
            self._write(conversation)
        return conversation

    def get(self, cid):
        path = self._path(cid)
        with self._lock:
            return self._read(path) if path else None

    def list(self):
        with self._lock:
            # Only files named like a chat: other settings live in this folder too.
            items = [self._read(p) for p in self.directory.glob("*.json") if self._path(p.stem)]
        items = sorted((c for c in items if c), key=lambda c: c["updated"], reverse=True)
        return [{"id": c["id"], "title": c["title"], "updated": c["updated"]} for c in items]

    def add_exchange(self, cid, user_text, reply, complete, truncated=False, sources=None,
                     origin=None, workspace=None):
        """Save one question and answer. Does nothing if the chat was deleted."""
        path = self._path(cid)
        with self._lock:
            conversation = self._read(path) if path else None
            if conversation is None:
                return
            if not conversation["messages"]:
                title = " ".join(user_text.split())
                conversation["title"] = title[:48] + ("…" if len(title) > 48 else "")
            conversation["messages"].append({"role": "user", "content": user_text})
            answer = {"role": "assistant", "content": reply, "complete": complete}
            if truncated:
                answer["truncated"] = True
            if sources is not None:
                answer["sources"] = sources
            if origin:
                answer["origin"] = origin
            if workspace:
                answer["workspace"] = workspace
            conversation["messages"].append(answer)
            conversation["updated"] = time.time()
            self._write(conversation)

    def rename(self, cid, title):
        path = self._path(cid)
        with self._lock:
            conversation = self._read(path) if path else None
            if conversation is None:
                return False
            conversation["title"] = title[:80]
            self._write(conversation)
            return True

    def delete(self, cid):
        path = self._path(cid)
        with self._lock:
            if not path or not path.exists():
                return False
            path.unlink()
            return True
