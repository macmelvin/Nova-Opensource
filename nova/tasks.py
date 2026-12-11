"""Task storage, validation, duplicate prevention and reminders."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date, datetime

from .when import SGT, now_sg

PRIORITIES = ("urgent", "high", "normal", "low")
STATUSES = ("open", "done")
EDITABLE = ("title", "notes", "due_date", "due_time", "priority", "status")
DEFAULT_REMINDER_TIME = "09:00"  # for tasks with a date but no time


class TaskError(Exception):
    def __init__(self, message, code=400, existing=None):
        super().__init__(message)
        self.code = code
        self.existing = existing


def validate(fields):
    """Check user or model supplied values. Returns a clean copy or raises TaskError."""
    if not isinstance(fields, dict):
        raise TaskError("Invalid task.")
    unknown = set(fields) - set(EDITABLE)
    if unknown:
        raise TaskError("Unknown field: %s" % ", ".join(sorted(unknown)))
    clean = {}
    for key, value in fields.items():
        if not isinstance(value, str):
            raise TaskError("%s must be text." % key)
        clean[key] = value.strip()
    if "title" in clean:
        clean["title"] = " ".join(clean["title"].split())
        if not 0 < len(clean["title"]) <= 200:
            raise TaskError("A title of 1 to 200 characters is required.")
    if len(clean.get("notes", "")) > 2000:
        raise TaskError("Notes are limited to 2000 characters.")
    if clean.get("due_date"):
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", clean["due_date"]):
                raise ValueError
            date.fromisoformat(clean["due_date"])
        except ValueError:
            raise TaskError("Due date must be a real date (YYYY-MM-DD).")
    if clean.get("due_time") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", clean["due_time"]):
        raise TaskError("Due time must be HH:MM.")
    if "priority" in clean and clean["priority"] not in PRIORITIES:
        raise TaskError("Priority must be one of: %s." % ", ".join(PRIORITIES))
    if "status" in clean and clean["status"] not in STATUSES:
        raise TaskError("Status must be open or done.")
    return clean


def _key(task):
    title = re.sub(r"[\W_]+", "", task["title"].casefold())
    return (title or task["title"], task["due_date"], task["due_time"])


def remind_at(task):
    if not task["due_date"]:
        return None
    stamp = "%sT%s" % (task["due_date"], task["due_time"] or DEFAULT_REMINDER_TIME)
    return datetime.fromisoformat(stamp).replace(tzinfo=SGT)


class TaskStore:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
        self.directory = directory
        self.path = directory / "tasks.json"
        self._lock = threading.RLock()

    def _load(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))["tasks"]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError):
            # Never overwrite a file we cannot read: the user's tasks may be in it.
            raise TaskError("The task file is damaged: %s" % self.path, 500)

    def _save(self, tasks):
        fd, tmp = tempfile.mkstemp(dir=str(self.directory), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "tasks": tasks}, handle, ensure_ascii=False, indent=1)
        os.replace(tmp, str(self.path))

    def list(self):
        with self._lock:
            return self._load()

    def find_duplicate(self, task, ignore_id=None):
        """An open task with the same title, date and time."""
        for other in self.list():
            if other["id"] != ignore_id and other["status"] == "open" and _key(other) == _key(task):
                return other
        return None

    def _check(self, task, ignore_id=None):
        if task["due_time"] and not task["due_date"]:
            raise TaskError("Choose a date for that time.")
        if task["status"] == "open":
            existing = self.find_duplicate(task, ignore_id)
            if existing:
                raise TaskError("You already have this task.", 409, existing)

    def create(self, fields):
        clean = validate(fields)
        if "title" not in clean:
            raise TaskError("A title is required.")
        stamp = now_sg().isoformat(timespec="seconds")
        task = {"id": uuid.uuid4().hex, "title": "", "notes": "", "due_date": "",
                "due_time": "", "priority": "normal", "status": "open",
                "created": stamp, "updated": stamp, "completed": "", "reminded_for": ""}
        task.update(clean)
        task["status"] = "open"
        with self._lock:
            tasks = self._load()
            self._check(task)
            tasks.append(task)
            self._save(tasks)
        return task

    def update(self, task_id, fields):
        clean = validate(fields)
        with self._lock:
            tasks = self._load()
            for index, old in enumerate(tasks):
                if old["id"] == task_id:
                    break
            else:
                raise TaskError("Task not found.", 404)
            task = dict(old, **clean)
            self._check(task, ignore_id=task_id)
            stamp = now_sg().isoformat(timespec="seconds")
            task["updated"] = stamp
            if task["status"] != old["status"]:
                task["completed"] = stamp if task["status"] == "done" else ""
            tasks[index] = task
            self._save(tasks)
        return task

    def delete(self, task_id):
        with self._lock:
            tasks = self._load()
            remaining = [t for t in tasks if t["id"] != task_id]
            if len(remaining) == len(tasks):
                raise TaskError("Task not found.", 404)
            self._save(remaining)

    def send_due_reminders(self, notify, now=None):
        """Notify once per due date/time. Reminders missed while closed are sent late."""
        now = now or now_sg()
        sent = []
        with self._lock:
            tasks = self._load()
            for task in tasks:
                when = remind_at(task)
                if task["status"] != "open" or when is None or when > now:
                    continue
                if task["reminded_for"] == when.isoformat():
                    continue
                if notify(task):
                    task["reminded_for"] = when.isoformat()
                    sent.append(task)
            if sent:
                self._save(tasks)
        return sent


def mac_notify(task):
    """Show a macOS notification. The title is passed as data, never as script."""
    if sys.platform != "darwin":
        return False
    due = " ".join(part for part in (task["due_date"], task["due_time"]) if part)
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", "on run argv", "-e",
             'display notification (item 1 of argv) with title "NOVA reminder" '
             'subtitle (item 2 of argv) sound name "Glass"', "-e", "end run",
             task["title"], "Due " + due],
            check=True, capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def start_reminders(store, notify=mac_notify, interval=20):
    def loop():
        while True:
            try:
                store.send_due_reminders(notify)
            except Exception as err:  # keep reminding even if one check fails
                print("Reminder check failed: %s" % type(err).__name__, file=sys.stderr)
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True).start()
