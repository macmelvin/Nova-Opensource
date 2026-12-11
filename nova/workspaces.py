"""Knowledge workspaces, and the notes NOVA looks after inside them.

Each workspace (Personal, Business, and one per client) has its own index file, its own
folders and its own notes. A question is answered from exactly one of them. A folder can
belong to only one workspace.

Notes are encrypted. Saving one needs your approval of the exact text, and adds a version:
nothing is ever overwritten or deleted. Folders you approve are still only read.
"""
import difflib
import json
import os
import re
import secrets
import threading

from . import knowledge
from .approvals import Approvals
from .auth import seal, unseal, write_private
from .knowledge import BrainError
from .when import now_sg

FIXED = (("personal", "Personal"), ("business", "Business"))
CLIENT_ID = re.compile(r"client-[0-9a-f]{8}")
NOTE_ID = re.compile(r"[0-9a-f]{16}")
MAX_CLIENTS = 50
MAX_NOTES = 500
MAX_VERSIONS = 200
MAX_NOTE_CHARS = 100_000
KINDS = ("note", "report")


class Workspaces:
    def __init__(self, personal):
        # Personal is the index NOVA already had, left where it is.
        self.personal = personal
        self.root = personal.directory / "workspaces"
        self.registry = personal.directory / "workspaces.json"
        self.brains = {"personal": personal}
        self.lock = threading.RLock()

    def _clients(self):
        if not self.registry.exists():
            return []
        try:
            found = json.loads(self.registry.read_text(encoding="utf-8"))["clients"]
            assert all(CLIENT_ID.fullmatch(c["id"]) and isinstance(c["name"], str) for c in found)
            return found
        except (OSError, ValueError, KeyError, TypeError, AssertionError):
            raise BrainError("The workspace list is damaged: %s" % self.registry, 500)

    def list(self):
        return ([{"id": i, "name": n, "kind": i} for i, n in FIXED]
                + [{"id": c["id"], "name": c["name"], "kind": "client"} for c in self._clients()])

    def name(self, workspace):
        for found in self.list():
            if found["id"] == workspace:
                return found["name"]
        raise BrainError("Workspace not found.", 404)

    def brain(self, workspace):
        """The index of one workspace. Only a listed id is ever turned into a path."""
        self.name(workspace)
        with self.lock:
            if workspace not in self.brains:
                self.brains[workspace] = knowledge.Brain(self.root / workspace, self.personal.protected)
            return self.brains[workspace]

    def add_client(self, name):
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not 0 < len(name) <= 60:
            raise BrainError("Give the client workspace a name of up to 60 characters.")
        with self.lock:
            if any(w["name"].casefold() == name.casefold() for w in self.list()):
                raise BrainError("There is already a workspace with that name.", 409)
            clients = self._clients()
            if len(clients) >= MAX_CLIENTS:
                raise BrainError("That is the most client workspaces NOVA keeps.")
            new = {"id": "client-" + secrets.token_hex(4), "name": name}
            write_private(self.registry, json.dumps(
                {"version": 1, "clients": clients + [new]}, ensure_ascii=False).encode())
        return dict(new, kind="client")

    def add_folder(self, workspace, path):
        brain = self.brain(workspace)
        with self.lock:
            real = brain.check_folder(path)
            for other in self.list():
                if other["id"] == workspace:
                    continue
                for folder in self.brain(other["id"]).status()["folders"]:
                    if (real + "/").startswith(folder["path"] + "/") or \
                            (folder["path"] + "/").startswith(real + "/"):
                        raise BrainError("That folder is already in the %s workspace. A folder can "
                                         "belong to only one." % other["name"], 409)
            return brain.add_folder(path)


class Notes:
    def __init__(self, workspaces, now=now_sg):
        self.workspaces = workspaces
        self.now = now
        self.approvals = Approvals()
        self.lock = threading.RLock()

    def _folder(self, workspace):
        self.workspaces.name(workspace)
        return self.workspaces.root / workspace / "notes"

    def _load(self, key, workspace, note_id):
        folder = self._folder(workspace)
        if not isinstance(note_id, str) or not NOTE_ID.fullmatch(note_id):
            raise BrainError("Note not found.", 404)
        path = folder / (note_id + ".vault")
        if not path.is_file() or path.is_symlink():
            raise BrainError("Note not found.", 404)
        # The workspace is part of the seal: a file copied into another one won't open.
        return json.loads(unseal(key, path.read_bytes(), "note %s %s" % (workspace, note_id)))

    def _all(self, key, workspace):
        folder = self._folder(workspace)
        names = sorted(p.stem for p in folder.glob("*.vault")) if folder.is_dir() else []
        return [self._load(key, workspace, n) for n in names if NOTE_ID.fullmatch(n)]

    def count(self, workspace):
        folder = self._folder(workspace)
        return len(list(folder.glob("*.vault"))) if folder.is_dir() else 0

    def list(self, key, workspace):
        found = []
        for note in self._all(key, workspace):
            last = note["versions"][-1]
            found.append({"id": note["id"], "kind": note["kind"], "title": last["title"],
                          "version": last["n"], "updated": last["time"]})
        return sorted(found, key=lambda n: n["updated"], reverse=True)

    def documents(self, key, workspace):
        """The latest version of every note, for searching."""
        return [dict(n["versions"][-1], id=n["id"]) for n in self._all(key, workspace)]

    def read(self, key, workspace, note_id, version=None):
        note = self._load(key, workspace, note_id)
        chosen = note["versions"][-1]
        if version is not None:
            chosen = next((v for v in note["versions"] if v["n"] == version), None)
            if chosen is None:
                raise BrainError("That version doesn't exist.", 404)
        history = [{k: v[k] for k in ("n", "time", "origin", "title")} for v in note["versions"]]
        return {"id": note["id"], "kind": note["kind"], "current": note["versions"][-1]["n"],
                "version": chosen, "history": history[::-1]}

    def review(self, key, workspace, note_id, title, text, kind="note", origin="written by you",
               source=""):
        """What saving would do. Returns it with a one-time approval; nothing is written."""
        title = " ".join(title.split()) if isinstance(title, str) else ""
        if not 0 < len(title) <= 120:
            raise BrainError("Give it a title of up to 120 characters.")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_NOTE_CHARS:
            raise BrainError("Write something, up to %d characters." % MAX_NOTE_CHARS)
        if "\x00" in text:
            raise BrainError("That isn't plain text.")
        text = text.replace("\r\n", "\n").rstrip() + "\n"
        old = {"title": "", "text": "", "n": 0}
        if note_id:
            note = self._load(key, workspace, note_id)
            old, kind, source = note["versions"][-1], note["kind"], note.get("source", "")
            if (old["title"], old["text"]) == (title, text):
                raise BrainError("Nothing has changed.", 409)
            if len(note["versions"]) >= MAX_VERSIONS:
                raise BrainError("This note has reached %d versions. Start a new one." % MAX_VERSIONS)
        elif self.count(workspace) >= MAX_NOTES:
            raise BrainError("This workspace has the most notes it can hold.")
        if kind not in KINDS:
            raise BrainError("Choose a note or a report.")
        change = {"workspace": workspace, "id": note_id or "", "base": old["n"], "kind": kind,
                  "title": title, "text": text, "origin": origin, "source": source}
        diff = "\n".join(difflib.unified_diff(
            old["text"].splitlines(), text.splitlines(), "version %d" % old["n"], "new", lineterm="")) \
            if note_id else ""
        return {"change": change, "diff": diff, "old_title": old["title"],
                "workspace_name": self.workspaces.name(workspace),
                "approval": self.approvals.grant(self._subject(change), change)}

    @staticmethod
    def _subject(change):
        return "note %s %s" % (change.get("workspace"), change.get("id") or "new")

    def save(self, key, change, approval):
        if not isinstance(change, dict) or not self.approvals.use(approval, self._subject(change), change):
            raise BrainError("Approve this exact text first. Review it again.", 403)
        workspace = change["workspace"]
        with self.lock:
            if change["id"]:
                note = self._load(key, workspace, change["id"])
                if note["versions"][-1]["n"] != change["base"]:
                    raise BrainError("This note changed while you were editing. Open it again.", 409)
            else:
                note = {"id": secrets.token_hex(8), "kind": change["kind"], "source": change["source"],
                        "versions": []}
            note["versions"].append({
                "n": change["base"] + 1, "title": change["title"], "text": change["text"],
                "origin": change["origin"], "time": self.now().strftime("%Y-%m-%d %H:%M:%S")})
            path = self._folder(workspace) / (note["id"] + ".vault")
            if not change["id"] and os.path.lexists(str(path)):
                raise BrainError("Please save again.", 409)
            write_private(path, seal(key, json.dumps(note, ensure_ascii=False).encode(),
                                     "note %s %s" % (workspace, note["id"])))
        return {"id": note["id"], "version": change["base"] + 1}

    def restore(self, key, workspace, note_id, version):
        """An old version, proposed as the newest. History is kept."""
        old = self.read(key, workspace, note_id, version)["version"]
        return self.review(key, workspace, note_id, old["title"], old["text"],
                           origin="restored from version %d" % old["n"])

    def from_result(self, key, workspace, studio, workflow_id):
        """An automation's latest results as a report, for you to approve."""
        if not isinstance(workflow_id, str):
            raise BrainError("Results not found.", 404)
        name = studio._config(workflow_id)["name"]
        output = studio.output(key, workflow_id)
        if not output:
            raise BrainError("This automation has no results yet.", 404)
        # Saving the same automation again adds a version to its report.
        existing = next((n["id"] for n in self._all(key, workspace) if n.get("source") == workflow_id), None)
        return self.review(key, workspace, existing, name, report(name, output), kind="report",
                           origin="from the automation “%s”" % name, source=workflow_id)


def report(name, output):
    def line(text, limit=300):
        return " ".join(str(text).split())[:limit]

    lines = ["# %s" % line(name, 120), "", "Results from %s." % output["generated"], ""]
    if output["summary"]:
        lines += ["## Summary", "", output["summary"].strip(), ""]
    lines += ["## Items", ""]
    for row in output["rows"]:
        extra = [row.get("label", ""), line(row.get("change", ""), 40),
                 line(row.get("fields", {}).get("warning", ""), 80)]
        lines.append("- %s%s" % (line(row["title"]), "".join(" [%s]" % e for e in extra if e)))
        if row.get("detail"):
            lines.append("  %s" % line(row["detail"]))
    return "\n".join(lines)[:MAX_NOTE_CHARS - 1] + "\n"


def handle(notes, studio, key, operation, body):
    workspace = body.get("workspace")
    if operation == "list":
        return {"notes": notes.list(key, workspace)}
    if operation == "read":
        return notes.read(key, workspace, body.get("id"), body.get("version"))
    if operation == "review":
        return notes.review(key, workspace, body.get("id") or None, body.get("title"), body.get("text"),
                            kind=body.get("kind", "note"))
    if operation == "restore":
        return notes.restore(key, workspace, body.get("id"), body.get("version"))
    if operation == "fromresult":
        return notes.from_result(key, workspace, studio, body.get("workflow"))
    if operation == "save":
        return notes.save(key, body.get("change"), body.get("approval"))
    raise BrainError("Not found.", 404)
