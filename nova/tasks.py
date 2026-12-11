"""Task storage, validation, duplicate prevention, repeats, snoozing and reminders."""
import calendar
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date, datetime, timedelta

from .when import SGT, now_sg

PRIORITIES = ("urgent", "high", "normal", "low")
STATUSES = ("open", "in_progress", "done")  # "open" is shown as Pending
REPEATS = ("", "daily", "weekdays", "weekly", "monthly")
EDITABLE = ("title", "notes", "due_date", "due_time", "priority", "status", "repeat")
SNOOZE = {"10m": timedelta(minutes=10), "1h": timedelta(hours=1), "3h": timedelta(hours=3)}
# Fields added after the first release. Tasks saved earlier don't have them, and are
# left exactly as they are until you change them.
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
        raise TaskError("Status must be open, in_progress or done.")
    if "repeat" in clean and clean["repeat"] not in REPEATS:
        raise TaskError("Repeat must be daily, weekdays, weekly or monthly.")
    return clean


def _key(task):
    title = re.sub(r"[\W_]+", "", task["title"].casefold())
    return (title or task["title"], task["due_date"], task["due_time"])


def next_date(day, repeat, month_day=0):
    """The occurrence after `day`. Monthly keeps its day: 31 Jan, 28 Feb, 31 Mar."""
    if repeat == "daily":
        return day + timedelta(days=1)
    if repeat == "weekly":
        return day + timedelta(days=7)
    if repeat == "weekdays":
        day += timedelta(days=1)
        while day.weekday() > 4:
            day += timedelta(days=1)
        return day
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(month_day or day.day, calendar.monthrange(year, month)[1]))


def snoozed_until(task):
    value = task.get("snoozed_until")
    return datetime.fromisoformat(value) if value else None


def is_overdue(task, now):
    if task["status"] == "done" or not task["due_date"]:
        return False
    today = now.date().isoformat()
    return task["due_date"] < today or bool(
        task["due_date"] == today and task["due_time"]
        and task["due_time"] <= now.strftime("%H:%M"))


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
        """An unfinished task with the same title, date and time."""
        for other in self.list():
            if other["id"] != ignore_id and other["status"] != "done" and _key(other) == _key(task):
                return other
        return None

    def _check(self, task, ignore_id=None):
        if task["due_time"] and not task["due_date"]:
            raise TaskError("Choose a date for that time.")
        if task.get("repeat") and not task["due_date"]:
            raise TaskError("Choose a first date for a repeating task.")
        if task["status"] != "done":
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
                "created": stamp, "updated": stamp, "completed": "", "reminded_for": "",
                "repeat": "", "snoozed_until": ""}
        task.update(clean)
        task["status"] = "open"
        if task["repeat"] and task["due_date"]:
            task["month_day"] = int(task["due_date"][8:])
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
            moved = (task["due_date"], task["due_time"]) != (old["due_date"], old["due_time"])
            if moved:
                task["snoozed_until"] = ""
            if task.get("repeat") and (task["due_date"] != old["due_date"]
                                       or task["repeat"] != old.get("repeat")):
                task["month_day"] = int(task["due_date"][8:])
            finished = task["status"] == "done" and old["status"] != "done"
            reopened = old["status"] == "done" and task["status"] != "done"
            if finished:
                task["completed"], task["snoozed_until"] = stamp, ""
            elif task["status"] != "done":
                task["completed"] = ""
            tasks[index] = task
            if finished and task.get("repeat"):
                self._add_next(tasks, task, stamp)
            if reopened and task.get("next_id"):
                self._undo_next(tasks, task)
            self._save(tasks)
        return task

    def _add_next(self, tasks, done, stamp):
        """Completing a repeating task creates the next one, never one in the past."""
        if any(t["id"] == done.get("next_id") for t in tasks):
            return
        today = now_sg().date()
        month_day = done.get("month_day", 0)
        day = next_date(date.fromisoformat(done["due_date"]), done["repeat"], month_day)
        while day <= today:
            day = next_date(day, done["repeat"], month_day)
        task = dict(done, id=uuid.uuid4().hex, due_date=day.isoformat(), status="open",
                    created=stamp, updated=stamp, completed="", reminded_for="",
                    snoozed_until="")
        task.pop("next_id", None)
        same = [t for t in tasks if t["status"] != "done" and _key(t) == _key(task)]
        if same:
            done["next_id"] = same[0]["id"]
        else:
            tasks.append(task)
            done["next_id"] = task["id"]

    def _undo_next(self, tasks, reopened):
        """Un-ticking removes the next occurrence if you haven't touched it."""
        for other in tasks:
            if other["id"] == reopened["next_id"]:
                if other["status"] == "open" and other["updated"] == other["created"]:
                    tasks.remove(other)
                else:  # it has a life of its own, so this one stops repeating
                    reopened["repeat"] = ""
                break
        reopened.pop("next_id", None)

    def snooze(self, task_id, choice, now=None):
        """Delay the reminder. The due date does not change."""
        now = now or now_sg()
        if choice in SNOOZE:
            until = (now + SNOOZE[choice]).replace(second=0, microsecond=0)
        elif choice == "tomorrow":
            until = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        elif choice == "off":
            until = None
        else:
            raise TaskError("Snooze for 10m, 1h, 3h, tomorrow or off.")
        with self._lock:
            tasks = self._load()
            for task in tasks:
                if task["id"] == task_id:
                    break
            else:
                raise TaskError("Task not found.", 404)
            if task["status"] == "done":
                raise TaskError("That task is already completed.")
            task["snoozed_until"] = until.isoformat() if until else ""
            task["updated"] = now.isoformat(timespec="seconds")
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
                due, snooze = remind_at(task), snoozed_until(task)
                when = snooze or due
                if task["status"] == "done" or when is None or when > now:
                    continue
                if not snooze and task["reminded_for"] == when.isoformat():
                    continue
                if notify(task):
                    task["reminded_for"] = (due or when).isoformat()
                    if snooze:
                        task["snoozed_until"] = ""
                    sent.append(task)
            if sent:
                self._save(tasks)
        return sent


def mac_notify(task):
    due = " ".join(part for part in (task["due_date"], task["due_time"]) if part)
    return show_notification("NOVA reminder", task["title"], "Due " + due if due else "Snoozed reminder")


def show_notification(heading, message, subtitle):
    """Show a macOS notification. Text is passed as data, never as script."""
    if sys.platform != "darwin":
        return False
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", "on run argv", "-e",
             'display notification (item 1 of argv) with title (item 2 of argv) '
             'subtitle (item 3 of argv) sound name "Glass"', "-e", "end run",
             message, heading, subtitle],
            check=True, capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def start_reminders(store, notify=mac_notify, interval=20, also=None, may=lambda: True):
    def loop():
        while True:
            try:
                if may():  # only the computer in charge of scheduled work reminds you
                    store.send_due_reminders(notify)
                    if also:
                        also()
                store.last_check, store.check_failed = time.time(), ""
            except Exception as err:  # keep reminding even if one check fails
                store.last_check, store.check_failed = time.time(), type(err).__name__
                print("Reminder check failed: %s" % type(err).__name__, file=sys.stderr)
            time.sleep(interval)
    store.last_check, store.check_failed = time.time(), ""
    threading.Thread(target=loop, daemon=True).start()
