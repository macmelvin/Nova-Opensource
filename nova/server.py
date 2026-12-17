"""Local web server: static UI, conversation API and streaming chat."""
import hashlib
import html
import json
import os
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import cloudai, briefing, config, licence, platforms
from . import knowledge, migrate, sysmon, updates, vault, wizard
from . import websearch, support
from . import accounts, gcalendar, gtasks, backup, dashboard, modes, wabridge, calendars, connections, health, inbox, mail, mcphub, studio, workspaces
from .device import Device, DeviceError
from .remote import Remote, RemoteError
from .sysmon import filevault_status
from .workflows import WorkflowError
from .mcpclient import MCPError
from . import wamedia, whatsapp
from .auth import Auth, AuthError
from .extract import draft_task
from .secondbrain import MAX_FILE as SECOND_MAX_FILE, SecondBrain, SecondBrainError
from .memory import approved as memory_approved
from .memory import (MemoryError_, MemoryStore, blocked_reason, context_block, handle_command,
                     parse_command, should_pin)
from .engine import TRUNCATED, EngineError, OllamaEngine
from .store import Store, lock_down
from .tasks import TaskError, TaskStore, show_notification, start_reminders
from .voice import MAX_AUDIO_BYTES, Voice, VoiceError
from .when import now_sg

STATIC = Path(__file__).resolve().parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/markdown.js": ("markdown.js", "text/javascript; charset=utf-8"),
    "/tasks.js": ("tasks.js", "text/javascript; charset=utf-8"),
    "/today.js": ("today.js", "text/javascript; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/shell.js": ("shell.js", "text/javascript; charset=utf-8"),
    "/memory.js": ("memory.js", "text/javascript; charset=utf-8"),
    "/secondbrain.js": ("secondbrain.js", "text/javascript; charset=utf-8"),
    "/brain.js": ("brain.js", "text/javascript; charset=utf-8"),
    "/notes.js": ("notes.js", "text/javascript; charset=utf-8"),
    "/health.js": ("health.js", "text/javascript; charset=utf-8"),
    "/backup.js": ("backup.js", "text/javascript; charset=utf-8"),
    "/setup.js": ("setup.js", "text/javascript; charset=utf-8"),
    "/pair.html": ("pair.html", "text/html; charset=utf-8"),
    "/pair.js": ("pair.js", "text/javascript; charset=utf-8"),
    "/whatsapp.js": ("whatsapp.js", "text/javascript; charset=utf-8"),
    "/calendar.js": ("calendar.js", "text/javascript; charset=utf-8"),
    "/mail.js": ("mail.js", "text/javascript; charset=utf-8"),
    "/mcp.js": ("mcp.js", "text/javascript; charset=utf-8"),
    "/studio.js": ("studio.js", "text/javascript; charset=utf-8"),
    "/inbox.js": ("inbox.js", "text/javascript; charset=utf-8"),
    "/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
    "/intel.js": ("intel.js", "text/javascript; charset=utf-8"),
    "/brainmap.js": ("brainmap.js", "text/javascript; charset=utf-8"),
    "/gtasks.js": ("gtasks.js", "text/javascript; charset=utf-8"),
    "/voice.js": ("voice.js", "text/javascript; charset=utf-8"),
    "/resampler.js": ("resampler.js", "text/javascript; charset=utf-8"),
    "/capture-worklet.js": ("capture-worklet.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


# "Do I have any new emails?": answered from the connected inbox (read-only), without the model.
EMAIL_ASK = re.compile(
    r"\b(?:any|new|unread|latest|recent|check|show|list)\b.{0,30}\b(?:e-?mails?|inbox|mail)\b"
    r"|\b(?:e-?mails?|inbox)\b.{0,20}\b(?:new|unread|today|waiting)\b|(?:新|未读).{0,6}邮件|邮件.{0,6}(?:新|未读)", re.I)
TASK_TALK = re.compile(r"\btasks?\b|\breminders?\b|to-?do|任务|待办|提醒事项|设.{0,4}提醒", re.I)
# The model has no clock. It is told the time only when the message is about time.
TIME_TALK = re.compile(
    r"\b(?:time|date|day|today|tonight|tomorrow|yesterday|week(?:end)?|month|year|o'clock)\b"
    r"|几点|時間|时间|日期|今天|明天|昨天|星期|礼拜|几号|几月|今年|现在", re.I)


ASKS_LANGUAGE = re.compile(
    r"english|chinese|mandarin|malay|tamil|japanese|korean|french|spanish|german|translat|"
    r"中文|英文|英语|汉语|华语|日语|翻译", re.I)
ENGLISH_WORDS = re.compile(
    r"\b(?:the|is|are|was|what|how|you|my|i|a|an|to|of|and|can|please|where|who|when|why|"
    r"which|do|does|give|tell|me|in|on|for)\b", re.I)


def language_note(text, memories=()):
    """Tell the model which language this reply should be in, when that is clear."""
    if ASKS_LANGUAGE.search(text) or any(
            ASKS_LANGUAGE.search(m["text"]) and should_pin(m["text"]) for m in memories):
        return ""  # the user has said which language they want
    chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
    if chinese and chinese >= len(re.findall(r"[A-Za-z]+", text)):
        return "\n\n请用简体中文回答。"
    if not chinese and ENGLISH_WORDS.search(text):
        return "\n\nThe user wrote in English, so reply in English only."
    return ""


def source_build():
    """A fingerprint of the program's own files, to notice an update while running."""
    digest = hashlib.sha256()
    for path in sorted(list(STATIC.parent.glob("*.py")) + list(STATIC.parent.glob("*.js"))
                       + list(STATIC.glob("*"))):
        if path.is_file():
            digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:12]


def clock_note(now):
    english = now.strftime("%I:%M %p on %A, %d %B %Y").lstrip("0")
    chinese = "%d年%d月%d日 星期%s %02d:%02d" % (
        now.year, now.month, now.day, "一二三四五六日"[now.weekday()], now.hour, now.minute)
    return ("\n\nThe computer's clock reads %s, Singapore time (%s). You do know the time "
            "and date, even if an earlier reply said otherwise. Answer in one short sentence."
            % (english, chinese))


def estimate_tokens(text):
    """Deliberately generous: about 1 token per Chinese character, 1 per 3.5 others."""
    wide = sum(1 for c in text if ord(c) > 0x2E7F)
    return wide + int((len(text) - wide) / 3.5) + 4


def history_budget():
    return config.CONTEXT_TOKENS - config.MAX_REPLY_TOKENS - config.RESERVED_TOKENS


def build_prompt(history, user_text, memories=(), style_note=""):
    """System prompt, relevant memories, as much recent history as fits, then the message.

    Returns (messages, number of older messages left out).
    """
    kept, used = [], estimate_tokens(user_text)
    # What was answered from Business or a client's files stays out of ordinary chat.
    history = [m for index in range(0, len(history) - 1, 2) for m in history[index:index + 2]
               if history[index + 1].get("workspace", "personal") == "personal"]
    # History is stored in user/assistant pairs; keep or drop a whole pair.
    for index in range(len(history) - 2, -1, -2):
        pair = history[index:index + 2]
        used += sum(estimate_tokens(m["content"]) for m in pair)
        if used > history_budget():
            break
        kept[:0] = [{"role": m["role"], "content": m["content"]} for m in pair]
    system = config.SYSTEM_PROMPT + (config.HISTORY_NOTE if kept else "")
    if TASK_TALK.search(user_text):
        system += config.TASK_NOTE
    if TIME_TALK.search(user_text):
        system += clock_note(now_sg())
    system += style_note
    system += context_block(list(memories))
    system += language_note(user_text, memories)
    messages = ([{"role": "system", "content": system}] + kept
                + [{"role": "user", "content": user_text}])
    return messages, len(history) - len(kept)


# All a customer installation will do before it has a passcode.
BEFORE_PASSCODE = {"/api/status", "/api/settings", "/api/setup/status", "/api/setup/passcode",
                   "/api/setup/ollama", "/api/setup/model", "/api/setup/pull",
                   "/api/setup/voice", "/api/setup/getvoice", "/api/setup/getprograms"}


def google_tasks_due(data, today):
    """Today's Google Tasks for a report: [] when not connected, None when they can't be read."""
    if not gtasks.status(data)["connected"]:
        return []
    try:
        return [t for t in gtasks.tasks(data, today, 0)["tasks"] if t["due"] == today]
    except (gtasks.GTasksError, OSError, ValueError, KeyError):
        return None


class NovaServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, engine, store, tasks=None, memory=None, voice=None, brain=None, web=None,
                 auth=None, wa=None, calendar=None, email=None, hub=None, notify=None):
        super().__init__(address, Handler)
        # The interface is read once, so it always matches the code that is running.
        self.build = source_build()
        self.assets = {path: (STATIC / name).read_bytes().replace(b"__BUILD__", self.build.encode())
                       for path, (name, _) in FILES.items()}
        self.engine = engine
        self.store = store
        self.customer = config.CUSTOMER
        self.tasks = tasks or TaskStore(store.directory / "tasks")
        self.schedule = briefing.Schedule(self.tasks.directory)
        self.memory = memory or MemoryStore(store.directory / "memory")
        self.second = SecondBrain(store.directory / "second")
        self.voice = voice or Voice()
        self.brain = brain or knowledge.Brain(store.directory / "brain", store.directory)
        self.web = web or websearch.Web(store.directory)
        self.auth = auth or Auth(store.directory)
        self.wa = wa or whatsapp.WhatsApp(store.directory)
        # Real accounts only if the owner connected them in a terminal; otherwise demo data.
        saved = connections.load(store.directory)
        apple = saved["calendar"]
        self.calendar = calendar or calendars.Calendar(
            gcalendar.GoogleCalendar(store.directory) if apple and apple.get("source") == "google" else
            calendars.AppleCalendar(writable=apple.get("allow_changes") is True) if apple
            else calendars.NoCalendar() if saved["mail"] else None)
        self.mail = email or mail.Mail(store.directory, mail.ImapMail(
            saved["mail"], connections.read_password) if saved["mail"] else None)
        self.accounts = accounts.Accounts(self)
        self.bridge = wabridge.Bridge(self, notify=notify)
        self.preferences = modes.Preferences(store.directory)
        self.wa.proof = self.preferences.prove
        self.notifier = modes.Notifier(self, notify or (lambda *a: False))
        if wa is None:
            self.bridge.apply()  # real accounts only when set up; never in a customer build
        self.hub = hub or mcphub.Hub(store.directory)
        # One reply at a time: a 16 GB machine cannot usefully run two.
        self.generating = threading.Lock()
        self.workspaces = workspaces.Workspaces(self.brain)
        self.notes = workspaces.Notes(self.workspaces)
        self.studio = studio.Studio(store.directory, self.tasks, self.calendar, self.mail, self.brain,
                                    self.hub, engine, self.generating, notify=notify)
        self.studio.google_today = lambda today: google_tasks_due(store.directory, today)
        self.inbox = inbox.Inbox(store.directory, self.mail, self.calendar, self.tasks, self.studio,
                                 self.hub, self.wa, engine)
        # Who this installation is, whether it runs scheduled work, and remote access (off).
        self.installation = Device(store.directory)
        self.studio.may_run = self.installation.may_schedule
        self.studio.owner_since = self.installation.owner_since
        self.studio.constrained = lambda: sysmon.current().memory()["pressure"] == "critical"
        self.remote = Remote(store.directory, self.auth, self.installation)
        self.backups = backup.Backups(store.directory, self.auth, self.installation, notify=notify)
        self.health = health.Health(self)
        self.setup = wizard.Setup(engine, self.auth, data=store.directory,
                                  home=config.HOME if config.INSTALLED else store.directory.parent)
        self.restart = False

    def unlock_data(self, key):
        """After sign-in: stored data can be read, and scheduled work can run."""
        if self.customer and not vault.is_on(self.store.directory):
            vault.enable(self.store.directory, key)
        vault.unlock(self.store.directory, key)
        self.studio.unlock(key)

    def server_close(self):
        vault.forget(self.store.directory)
        self.bridge.runner.close()  # quitting NOVA stops the bridges it started
        self.installation.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = "NOVA"
    sys_version = ""

    def log_message(self, fmt, *args):
        # Method, path and status only. Message text is never logged.
        super().log_message(fmt, *args)

    # --- helpers ---
    def _local_request(self):
        """Block DNS rebinding and cross-site requests from other web pages."""
        port = self.server.server_address[1]
        allowed = ("127.0.0.1:%d" % port, "localhost:%d" % port)
        if self.headers.get("Host") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in tuple("http://" + a for a in allowed)

    # --- sign-in ---
    def _token(self):
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "nova_session_%d" % self.server.server_address[1]:
                return value
        return ""

    def _is_active(self, path):
        """Is this you doing something, rather than the page checking by itself?"""
        return self.headers.get("X-Nova-Idle") is None and not (
            self.command == "GET" and path in ("/api/status", "/api/tasks", "/api/briefing", "/api/health"))

    def _locked(self):
        """With a passcode set, everything but signing in needs a session."""
        path = urlsplit(self.path).path
        if not path.startswith("/api/") or path in ("/api/version", "/api/auth", "/api/auth/login"):
            return False
        if self.server.customer:
            refusal = None
            if re.match(r"/api/(wa|remote|chatgpt|gtasks|brain)(/|$)", path):
                refusal = "This is not part of this edition of NOVA."
            elif not self.server.auth.configured() and path not in BEFORE_PASSCODE:
                refusal = "Set your passcode first, in Setup."
            if refusal:
                self.close_connection = True
                self._error(403, refusal)
                return True
        if not self.server.customer and licence.enforced() and not any(
                path == p or path.startswith(p + "/") for p in licence.OPEN):
            if not licence.status(self.server.store.directory)["valid"]:
                licence.refresh(self.server.store.directory)  # a customer's new code, if one has been published
            if not licence.status(self.server.store.directory)["valid"]:
                self.close_connection = True
                self._error(402, "Your NOVA licence has ended, or is missing. Paste a new licence code on the licence screen.")
                return True
        if path in ("/api/licence/activate", "/api/licence/customer"):
            return False  # only a signed code or a customer ID is kept; the passcode lock must not block them
        if path == "/api/gtasks/callback":
            return False  # Google sends you back here from another site; the one-time state proves it is yours
        # Only requests made while you are using NOVA keep you signed in. This is the one place
        # that renews a session; everything else looks up the key without renewing it.
        # The page marks requests made when you haven't touched it, and the timed checks
        # don't count even without the mark.
        active = self._is_active(path)
        try:
            if not self.server.auth.configured() or self.server.auth.key(self._token(), active):
                return False
            code, message = 401, "NOVA is locked. Enter your passcode."
        except AuthError as err:  # a damaged passcode file keeps NOVA locked
            code, message = err.code, str(err)
        self.close_connection = True
        self._error(code, message)
        return True

    def _cookie(self, value, extra=""):
        return "nova_session_%d=%s; HttpOnly; SameSite=Strict; Path=/%s" % (
            self.server.server_address[1], value, extra)

    def _login(self, body):
        if not self.server.auth.configured():
            return self._error(400, "No passcode is set.")
        try:
            token = self.server.auth.login(body.get("passcode"))
        except AuthError as err:
            return self._error(err.code, str(err))
        self.set_cookie = self._cookie(token)
        # Automations can run from now until NOVA stops.
        self.server.unlock_data(self.server.auth.key(token, False))
        self._json(200, {"ok": True})

    def _logout(self):
        self.server.auth.logout(self._token())
        self.set_cookie = self._cookie("", "; Max-Age=0")
        self._json(200, {"ok": True})

    def _setup(self, operation, body):
        """First-launch setup and updates. Once a passcode exists, you must be signed in."""
        try:
            if operation == "encryption":
                return self._encryption(body)
            if operation == "passcode":
                fresh = self.server.customer or migrate.is_empty(self.server.store.directory)
                token = self.server.setup.set_passcode(body.get("passcode"))
                if fresh:  # nothing to convert yet, so protect it from the start
                    vault.enable(self.server.store.directory, self.server.auth.key(token, False))
                self.set_cookie = self._cookie(token)
                self.server.unlock_data(self.server.auth.key(token, False))
                return self._json(200, {"ok": True})
            if operation == "changepasscode":  # the data key stays; only what unlocks it changes
                if self.client_address[0] not in accounts.LOCAL or not self.server.auth.configured():
                    return self._error(403, "Change the passcode on the computer NOVA runs on.")
                self.server.accounts._confirm(body.get("current"))
                self.server.auth.set_passcode(body.get("passcode"), body.get("current"))
                token = self.server.auth.login(body.get("passcode"))
                self.set_cookie = self._cookie(token)
                self.server.unlock_data(self.server.auth.key(token, False))
                return self._json(200, {"ok": True})
            if operation == "choose":
                return self._json(200, {"path": choose_folder()})
            if operation == "voice":
                return self._json(200, self.server.voice.status())
            if operation == "getprograms":
                if self.client_address[0] not in accounts.LOCAL:
                    return self._error(403, "Install programs from the computer NOVA runs on.")
                self.server.voice.get_programs()
                return self._json(200, {"ok": True})
            if operation == "claim":
                if self.client_address[0] not in accounts.LOCAL or not self.server.auth.configured():
                    return self._error(403, "Do this on the computer NOVA runs on, with a passcode set.")
                self.server.accounts._confirm(body.get("passcode"))
                self.server.installation.claim(old_device_gone=True)
                return self._json(200, {"ok": True})
            if operation == "getvoice":
                self.server.voice.get_model()
                return self._json(200, {"ok": True})
            if operation == "update":
                self._backup_before_update(body)
            if operation == "restart":
                if not config.INSTALLED:
                    return self._error(409, "Quit NOVA and start it again.")
                self.server.restart = True
                self._json(200, {"ok": True})
                return threading.Thread(target=self.server.shutdown, daemon=True).start()
            return self._json(200, wizard.handle(self.server.setup, operation, body))
        except VoiceError as err:
            return self._error(err.code, str(err))
        except (wizard.SetupError, migrate.MigrationError, updates.UpdateError, knowledge.BrainError,
                backup.BackupError, AuthError, DeviceError) as err:
            return self._error(err.code, str(err))
        except OSError as err:
            return self._error(500, "That didn't work: %s." % (err.strerror or type(err).__name__))

    def _backup_before_update(self, body):
        """A fresh backup first, so there is a way back for your data as well as the program."""
        backups = self.server.backups
        settings = backups.settings()
        if settings["folder"] and settings["confirmed"]:
            backups.create(self.server.studio.key, "before update")
        elif body.get("without_backup") is not True:
            raise wizard.SetupError("Set up a backup first, or tick to update without one.", 409)

    def _encryption(self, body):
        """Turn encryption of stored data on or off. Needs the passcode again and your say-so."""
        if not self.server.auth.configured():
            return self._error(409, "Set a passcode first.")
        if self.server.customer and body.get("on") is False:
            return self._error(403, "This edition always keeps your data encrypted.")
        if body.get("approved") is not True or not isinstance(body.get("on"), bool):
            return self._error(403, "Tick the box to confirm.")
        try:
            token = self.server.auth.login(body.get("passcode"))
        except AuthError as err:
            return self._error(err.code, str(err))
        key = self.server.auth.key(token, False)
        self.server.auth.logout(token)
        with self.server.generating:  # not while a reply is being saved
            (vault.enable if body["on"] else vault.disable)(self.server.store.directory, key)
        self._json(200, {"ok": True, "encrypted": body["on"]})

    def _wa_key(self):
        key = self.server.auth.key(self._token(), False) if self.server.auth.configured() else None
        if key is None:
            self._error(403, "WhatsApp needs a passcode.")
        return key

    def _second_get(self):
        url = urlsplit(self.path)
        one = lambda name: parse_qs(url.query).get(name, [""])[0]
        try:
            if url.path == "/api/second":
                return self._json(200, self.server.second.list(one("q"), one("tag")))
            if url.path == "/api/second/file":
                data, ctype, name = self.server.second.file(one("id"), one("file"))
                disposition = "inline" if ctype.startswith("image/") else "attachment"  # never run or render a PDF or video here
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", '%s; filename="%s"' % (disposition, name.replace('"', "")))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
        except SecondBrainError as err:
            return self._error(err.code, str(err))
        self._error(404, "Not found.")

    def _second_post(self):
        url = urlsplit(self.path)
        one = lambda name: parse_qs(url.query).get(name, [""])[0]
        try:
            if url.path == "/api/second/file":  # raw bytes, checked by what is inside
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if not 0 < length <= SECOND_MAX_FILE:
                    self.close_connection = True
                    return self._error(413, "Choose a file up to 20 MB.")
                stored = self.server.second.add_file(one("id"), one("name"), self.rfile.read(length))
                return self._json(200, stored)
            body = self._body()
            if body is None:
                return
            if url.path == "/api/second/item":
                return self._json(200, self.server.second.add(body.get("text"), body.get("tags")))
            if url.path == "/api/second/update":
                fields = {k: body[k] for k in ("text", "tags", "pinned") if k in body}
                return self._json(200, self.server.second.update(str(body.get("id", "")), fields))
            if url.path == "/api/second/delete":
                self.server.second.delete(str(body.get("id", "")))
                return self._json(200, {"deleted": True})
            if url.path == "/api/second/filedelete":
                self.server.second.delete_file(str(body.get("id", "")), str(body.get("file", "")))
                return self._json(200, {"deleted": True})
        except SecondBrainError as err:
            return self._error(err.code, str(err))
        self._error(404, "Not found.")

    def _wa_attach(self):
        """A picture, video or voice note as raw bytes. It becomes a draft; nothing is sent."""
        key = self._wa_key()
        if key is None:
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= wamedia.MAX_MEDIA:
            self.close_connection = True
            return self._error(413, "Choose a file up to 30 MB.")
        data = self.rfile.read(length)
        query = parse_qs(urlsplit(self.path).query)
        one = lambda name: query.get(name, [""])[0]
        try:
            draft = self.server.wa.attach(key, one("account"), one("chat"), one("name"), data, one("voice") == "1")
        except (whatsapp.WhatsAppError, AuthError) as err:
            return self._error(err.code, str(err))
        except wamedia.MediaError as err:
            return self._error(err.code, str(err))
        self._json(200, draft)

    def _wa_file(self, staged):
        """Show a picture, video or voice note: one you are about to send, or one that was sent to you."""
        key = self._wa_key()
        if key is None:
            return
        query = parse_qs(urlsplit(self.path).query)
        one = lambda name: query.get(name, [""])[0]
        try:
            if staged:
                path, ctype = self.server.wa.staged_file(key, one("account"), one("chat"), one("draft"))
            else:
                path, ctype = self.server.wa.incoming_file(key, one("account"), one("chat"), one("id"))
            size = path.stat().st_size
            start, end = 0, size - 1
            ranged = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if ranged and (ranged.group(1) or ranged.group(2)):  # video needs ranges to play and skip around
                if ranged.group(1):
                    start = int(ranged.group(1))
                    end = min(int(ranged.group(2)), size - 1) if ranged.group(2) else size - 1
                else:
                    start = max(size - int(ranged.group(2)), 0)
                if start > end or start >= size:
                    return self._error(416, "That part of the file does not exist.")
            with open(str(path), "rb") as handle:
                handle.seek(start)
                data = handle.read(end - start + 1)
        except (whatsapp.WhatsAppError, AuthError) as err:
            return self._error(err.code, str(err))
        except OSError:
            return self._error(404, "That file is not available.")
        partial = bool(ranged and (ranged.group(1) or ranged.group(2)))
        extra = [("Accept-Ranges", "bytes"), ("Content-Disposition", "inline")]
        if partial:
            extra.append(("Content-Range", "bytes %d-%d/%d" % (start, end, size)))
        self._headers(206 if partial else 200, ctype, len(data), extra)
        self.wfile.write(data)

    def _wa_qr(self):
        """The linking code: shown only to the unlocked owner at this computer."""
        if self._wa_key() is None or self.client_address[0] not in accounts.LOCAL:
            return self._error(403, "Unlock NOVA on this computer to link WhatsApp.")
        data = self.server.bridge.qr(parse_qs(urlsplit(self.path).query).get("slot", [""])[0])
        if data is None:
            return self._error(404, "There is no code to show.")
        self._headers(200, "image/png", len(data))
        self.wfile.write(data)

    def _whatsapp(self, operation, body):
        key = self.server.auth.key(self._token(), False) if self.server.auth.configured() else None
        if key is None:
            return self._error(403, "WhatsApp needs a passcode. Set one in Setup & updates.")
        thinks = operation in ("summary", "suggest")
        if thinks and not self.server.generating.acquire(blocking=False):
            return self._error(409, "NOVA is still answering. Wait or press Stop.")
        try:
            if operation in ("notifystatus", "notifyset", "stylestatus", "styleset"):
                result = modes.handle(self.server, operation, body)
            elif operation.startswith("bridge"):
                result = wabridge.handle(self.server.bridge, operation, body,
                                         self.client_address[0] in accounts.LOCAL)
            else:
                result = whatsapp.handle(self.server.wa, key, self.server.engine, operation, body)
        except (whatsapp.WhatsAppError, AuthError) as err:
            return self._error(err.code, str(err))
        except EngineError as err:
            return self._error(502, str(err))
        finally:
            if thinks:
                self.server.generating.release()
        self._json(200, result)

    def _connected(self, kind, operation, body):
        """Calendar and email: private, so they need a passcode and an unlocked session."""
        key = self.server.auth.key(self._token(), False) if self.server.auth.configured() else None
        if key is None and kind == "mcp":
            return self._error(403, "MCP tools need a passcode. Set one in Setup & updates.")
        if key is None and kind == "auto":
            return self._error(403, "Automations need a passcode. Set one in Setup & updates.")
        if key is None and kind == "inbox":
            return self._error(403, "Smart Inbox needs a passcode. Set one in Setup & updates.")
        if key is None and kind == "notes":
            return self._error(403, "Notes need a passcode. Set one in Setup & updates.")
        if key is None and kind == "accounts":
            return self._error(403, "Connecting accounts needs a passcode: set one in Setup & updates.")
        if key is None and kind == "backup":
            return self._error(403, "Backups need a passcode. Set one in Setup & updates.")
        if key is None:
            return self._error(403, "Calendar and email need a passcode. Set one in Setup & updates.")
        # An automation run takes the model lock itself, only while it needs it.
        thinks = operation in ("summary", "suggest", "task", "ask", "draft")
        if thinks and not self.server.generating.acquire(blocking=False):
            return self._error(409, "NOVA is still answering. Wait or press Stop.")
        try:
            if kind == "backup":
                result = ({"path": choose_folder()} if operation == "choose"
                          else backup.handle(self.server.backups, key, operation, body))
            elif kind == "notes":
                result = workspaces.handle(self.server.notes, self.server.studio, key, operation, body)
            elif kind == "inbox":
                result = inbox.handle(self.server.inbox, key, operation, body)
            elif kind == "auto":
                result = studio.handle(self.server.studio, key, operation, body)
            elif kind == "mcp":
                result = mcphub.handle(self.server.hub, self.server.engine, operation, body)
            elif kind == "accounts":
                result = accounts.handle(self.server.accounts, operation, body,
                                         self.client_address[0] in accounts.LOCAL)
            elif kind == "cal":
                result = calendars.handle(self.server.calendar, operation, body)
            else:
                result = mail.handle(self.server.mail, key, self.server.engine, operation, body)
        except (calendars.CalendarError, mail.MailError, MCPError, WorkflowError, inbox.InboxError,
                knowledge.BrainError, backup.BackupError, AuthError, websearch.WebError) as err:
            return self._error(getattr(err, "code", 400), str(err))
        except EngineError as err:
            return self._error(502, str(err))
        finally:
            if thinks:
                self.server.generating.release()
        self._json(200, result)

    def _health(self, operation, body):
        monitor = self.server.health
        try:
            if operation == "report":
                return self._json(200, {"report": monitor.report()})
            if operation == "thresholds":
                return self._json(200, {"thresholds": monitor.set_thresholds(body.get("thresholds"))})
            if operation == "connections":
                # Reading calendar and email needs the same unlock as their own screens.
                if not self.server.auth.configured():
                    return self._error(403, "Testing calendar and email needs a passcode.")
                return self._json(200, monitor.test_connections())
            if operation == "model":
                if not self.server.generating.acquire(blocking=False):
                    return self._error(409, "NOVA is still answering. Wait or press Stop.")
                try:
                    return self._json(200, monitor.test_model())
                finally:
                    self.server.generating.release()
        except health.HealthError as err:
            return self._error(err.code, str(err))
        except EngineError as err:
            return self._error(502, str(err))
        self._error(404, "Not found.")

    def _email_answer(self, chinese):
        """Unread emails from the connected inbox: sender, subject and time only. Never sends or changes anything."""
        key = self.server.auth.key(self._token(), False) if self.server.auth.configured() else None
        if key is None:
            return "Unlock NOVA first, then ask again." if not chinese else "请先解锁 NOVA，然后再问一次。"
        try:
            overview = self.server.mail.overview()
        except (mail.MailError, AuthError) as err:
            return str(err)
        lines, unread_total = [], 0
        for account in overview["accounts"]:
            if account["error"]:
                lines.append("%s: %s" % (account["address"], account["error"]))
                continue
            unread = [m for m in account["messages"] if m["unread"]]
            unread_total += len(unread)
            head = ("%s：%d 封未读" if chinese else "%s: %d unread") % (account.get("address") or account["id"], len(unread))
            lines.append(head)
            for m in unread[:5]:
                lines.append("  • %s — %s (%s)" % (m["from_name"] or m["from_address"], m["subject"] or "(no subject)", m["time"]))
            if len(unread) > 5:
                lines.append("  … +%d more in Smart Inbox" % (len(unread) - 5))
        if not lines:
            return "No email account is connected. Add one in Setup & updates."
        if overview["synthetic"]:
            lines.append("(Demo mail: connect your own account in Setup & updates for real emails.)")
        if not unread_total and not overview["synthetic"]:
            lines.append("Nothing unread." if not chinese else "没有未读邮件。")
        return "\n".join(lines)

    def _inbox_line(self, chinese):
        """Counts from Smart Inbox for the briefing, only in an unlocked session."""
        key = self.server.auth.key(self._token(), False) if self.server.auth.configured() else None
        if key is None:
            return ""
        try:
            return "\n\n" + self.server.inbox.headline(key, chinese)
        except (inbox.InboxError, AuthError):
            return ""

    def _settings(self):
        """What is switched on. Read-only, and holds no secrets."""
        provider = self.server.web.provider()
        self._json(200, {
            "model": config.MODEL, "build": self.server.build, "customer": bool(self.server.customer),
            "passcode": self.server.auth.configured(), "filevault": filevault_status(),
            "system": platforms.system(),
            "limits": [{"feature": f, "why": w} for f, w in platforms.limits()],
            "search": provider.label if provider else None,
            "voice": bool(self.server.voice.status().get("input")),
            "calendar": {"demo": self.server.calendar.connector.synthetic,
                         "off": getattr(self.server.calendar.connector, "off", False),
                         "source": self.server.calendar.connector.name,
                         "can_change": self.server.calendar.connector.writable},
            "email": {"demo": self.server.mail.connector.synthetic,
                      "accounts": len(self.server.mail.connector.accounts()),
                      "can_send": any(a["can_send"] for a in self.server.mail.connector.accounts())},
            "whatsapp": {"demo": self.server.wa.connector.synthetic, "customer": bool(self.server.customer),
                         "accounts": 0 if self.server.wa.connector.synthetic else
                         len([a for a in self.server.wa.connector.accounts() if not a.get("restricted")]),
                         "view_only": 0 if self.server.wa.connector.synthetic else
                         len([a for a in self.server.wa.connector.accounts() if a.get("restricted")])},
            "data": str(self.server.store.directory),
            "on_this_computer": not getattr(self, "paired", None),
            "device": self._device_status(), "remote": self.server.remote.status()})

    def _device_status(self):
        scheduling, why = self.server.installation.scheduling()
        try:
            info = self.server.installation.info()
        except DeviceError as err:
            return {"name": "Unknown", "id": "", "mode": "", "scheduling": False, "why": str(err)}
        return {"name": info["name"], "id": info["id"][:8], "mode": info["mode"],
                "scheduling": scheduling, "why": why}

    def _remote(self, operation, body):
        """Only ways to shut devices out. Turning remote access on needs the terminal."""
        try:
            if operation == "revoke":
                self.server.remote.revoke(str(body.get("id")))
            elif operation == "disable":
                self.server.remote.disable()
            else:
                return self._error(404, "Not found.")
        except RemoteError as err:
            return self._error(err.code, str(err))
        self._json(200, {"ok": True})

    def _may_change(self):
        """Refuse changes from other sites, and from a page left over from another version."""
        if not self._local_request():
            self._error(403, "Local requests only.")
        elif (self.headers.get("Origin") is not None
              and self.headers.get("X-Nova-Build") != self.server.build):
            self.close_connection = True
            self._error(409, "NOVA was updated. Reload this page.")
        else:
            return not self._locked()
        return False

    def _headers(self, code, ctype, length=None, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        for name, value in extra:
            self.send_header(name, value)
        self.send_header("Cache-Control", "no-store")
        if getattr(self, "set_cookie", None):
            self.send_header("Set-Cookie", self.set_cookie)
            self.set_cookie = None
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; media-src 'self' blob:; "
                         "frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        self.end_headers()

    def _json(self, code, payload):
        data = json.dumps(payload).encode()
        self._headers(code, "application/json", len(data))
        self.wfile.write(data)

    def _error(self, code, message):
        self._json(code, {"error": message})

    def _body(self):
        """Parse a JSON object body, or answer with an error and return None."""
        if self.headers.get_content_type() != "application/json":
            self._error(415, "Expected application/json.")
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 100_000:
                self._error(413, "Request is empty or too large.")
                return None
            body = json.loads(self.rfile.read(length))
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._error(400, "Invalid JSON.")
            return None
        return body

    def _item_id(self, collection):
        parts = self.path.split("/")
        if len(parts) == 4 and parts[1:3] == ["api", collection]:
            return parts[3]
        return None

    def _conversation_id(self):
        return self._item_id("conversations")

    def _tasks(self, action):
        """Run a task operation and turn TaskError into an HTTP answer."""
        try:
            code, payload = action()
        except TaskError as err:
            return self._json(err.code, {"error": str(err), "existing": err.existing})
        self._json(code, payload)

    def _memory(self, action):
        try:
            code, payload = action()
        except MemoryError_ as err:
            return self._json(err.code, {"error": str(err), "conflicts": err.conflicts})
        self._json(code, payload)

    def _memory_command(self, body):
        text = body.get("text")
        if not isinstance(text, str) or len(text) > config.MAX_MESSAGE_CHARS:
            return self._error(400, "Message is missing or too long.")
        self._memory(lambda: (200, handle_command(self.server.memory, text.strip())))

    def _add_memory(self, body):
        def action():
            source = "suggested, you approved" if body.get("suggested") else "you added"
            replace_id = body.get("replace_id")
            item, created = self.server.memory.add(
                body.get("text"), source,
                replace_id if isinstance(replace_id, str) else None,
                body.get("keep_both") is True)
            return (201 if created else 200), item
        self._memory(action)

    def _briefing_summary(self, body):
        if not self.server.generating.acquire(blocking=False):
            return self._error(409, "NOVA is still answering. Wait or press Stop.")
        try:
            def action():
                data = briefing.build(self.server.tasks.list())
                return 200, {"summary": briefing.summarise(
                    self.server.engine, data, body.get("language") == "zh")}
            self._tasks(action)
        except EngineError as err:
            self._error(502, str(err))
        finally:
            self.server.generating.release()

    def _parse_task(self, body):
        text = body.get("text")
        if not isinstance(text, str) or not 0 < len(text.strip()) <= 500:
            return self._error(400, "Describe the task in up to 500 characters.")
        if not self.server.generating.acquire(blocking=False):
            return self._error(409, "NOVA is still answering. Wait or press Stop.")
        try:
            result = draft_task(self.server.engine, text.strip())
        finally:
            self.server.generating.release()

        def action():
            draft = result["draft"]
            result["duplicate"] = (self.server.tasks.find_duplicate(draft)
                                   if draft["title"] else None)
            return 200, result
        self._tasks(action)

    def _transcribe(self):
        """Raw WAV in, text out. The audio is not saved anywhere."""
        if self.headers.get_content_type() != "audio/wav":
            return self._error(415, "Expected audio/wav.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= MAX_AUDIO_BYTES:
            self.close_connection = True
            return self._error(413, "Recording is empty or too long.")
        data = self.rfile.read(length)
        query = parse_qs(urlsplit(self.path).query)
        try:
            result = self.server.voice.transcribe(data, query.get("language", ["auto"])[0])
        except VoiceError as err:
            return self._error(err.code, str(err))
        self._json(200, result)

    def _speak(self, body):
        try:
            audio = self.server.voice.speak(body.get("text"))
        except VoiceError as err:
            return self._error(err.code, str(err))
        try:
            self._headers(200, "audio/wav", len(audio))
            self.wfile.write(audio)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _brain(self, action):
        try:
            code, payload = action()
        except knowledge.BrainError as err:
            return self._error(err.code, str(err))
        self._json(code, payload)

    def _brain_post(self, body):
        spaces = self.server.workspaces
        workspace = body.get("workspace") or "personal"
        if self.path == "/api/brain/workspaces":
            return self._brain(lambda: (200, {"workspaces": spaces.list()}))
        if self.path == "/api/brain/client":
            return self._brain(lambda: (201, spaces.add_client(body.get("name"))))
        if self.path == "/api/brain/status":
            return self._brain(lambda: (200, spaces.brain(workspace).status()))
        if self.path == "/api/brain/folders":
            return self._brain(lambda: (201, spaces.add_folder(workspace, body.get("path"))))
        if self.path == "/api/brain/remove":
            folder = body.get("id")
            if type(folder) is not int:
                return self._error(404, "Folder not found.")
            return self._brain(
                lambda: (spaces.brain(workspace).remove_folder(folder), (200, {"ok": True}))[1])
        if self.path == "/api/brain/refresh":
            return self._brain(lambda: (200, spaces.brain(workspace).refresh(force=True)))
        if self.path == "/api/brain/search":
            query = body.get("query")
            if not isinstance(query, str) or not 0 < len(query.strip()) <= 500:
                return self._error(400, "Search with up to 500 characters.")
            return self._brain(lambda: (200, {"results": spaces.brain(workspace).search(
                query, limit=8, notes=self._notes(workspace))}))
        if self.path == "/api/brain/choose":
            return self._brain(lambda: (200, {"path": choose_folder()}))
        self._error(404, "Not found.")

    def _notes(self, workspace):
        """A workspace's notes, decrypted for this unlocked session only."""
        key = self.server.auth.key(self._token(), False) if self.server.auth.configured() else None
        if key is None:
            return []
        try:
            return self.server.notes.documents(key, workspace)
        except AuthError as err:
            raise knowledge.BrainError(str(err), err.code)

    def _web_prepare(self, body):
        """Propose a search query for the user to check. Nothing is sent anywhere."""
        if getattr(self, "paired", None):  # a paired device chats without the web
            if body.get("toggle"):
                return self._error(403, "Web search can only be used on the NOVA computer itself.")
            return self._json(200, {"web": False})
        message = body.get("message")
        if not isinstance(message, str) or len(message) > config.MAX_MESSAGE_CHARS:
            return self._error(400, "Message is missing or too long.")
        asked = websearch.is_request(message)
        # Memory instructions stay on this computer even with the web switch on.
        if not asked and not (body.get("toggle") is True and not parse_command(message)):
            return self._json(200, {"web": False})
        provider = self.server.web.provider()
        if provider is None:
            return self._error(503, "Web search is switched off.")
        # Check the user's own words first: rewording must not hide a password from the check.
        wanted = websearch.suggest_query(message)
        query = provider.suggest(wanted)
        problem = (websearch.query_problem(wanted) or websearch.query_problem(query)) if wanted else None
        if problem:
            return self._error(422, problem)
        try:
            saved = [m["text"] for m in self.server.memory.all()["items"]]
        except MemoryError_:
            saved = []
        self._json(200, {"web": True, "query": query, "provider": provider.label,
                         "warning": websearch.query_warning(query, saved)})

    def _gtasks_callback(self):
        query = parse_qs(urlsplit(self.path).query)
        try:
            if query.get("error"):
                raise gtasks.GTasksError("Google did not allow it. Nothing was connected.", 400)
            done = gtasks.finish(self.server.store.directory, (query.get("state") or [""])[0],
                                 (query.get("code") or [""])[0])
            if done == "calendar":
                self.server.accounts.use_google_calendar()
            message = "Google %s is connected. You can close this tab and go back to NOVA." % (
                "Calendar" if done == "calendar" else "Tasks")
        except gtasks.GTasksError as err:
            message = str(err)
        page = ("<!doctype html><meta charset=utf-8><title>NOVA</title><body style='font:18px system-ui;"
                "padding:48px'><p>%s</p>" % html.escape(message)).encode()
        self._headers(200, "text/html; charset=utf-8", len(page))
        self.wfile.write(page)

    def _web_answer(self, cid, text, query):
        """Search with exactly the approved query. No history or memories are added."""
        provider = self.server.web.provider()
        origin = "wikipedia" if provider and provider.name == "wikipedia" else "web"
        try:
            results = self.server.web.search(query)
        except websearch.WebError as err:
            return self._error(err.code, str(err))
        if results:
            self.server.preferences.prove("web")  # a real search worked (a date, nothing else)
        if not results:
            fixed = (websearch.NO_RESULTS_ZH if re.search(r"[\u4e00-\u9fff]", text)
                     else websearch.NO_RESULTS)
            return self._stream_reply(cid, None, text, sources=[], fixed=fixed, origin=origin)
        prompt = websearch.build_question(text, results, now_sg().strftime("%d %B %Y"))
        prompt[0]["content"] += language_note(text)
        self._stream_reply(cid, prompt, text, sources=websearch.sources(results), origin=origin,
                           checked_against=results)

    # --- routes ---
    def do_GET(self):
        if not self._local_request():
            return self._error(403, "Local requests only.")
        if self._locked():
            return
        if urlsplit(self.path).path.startswith("/api/second"):
            return self._second_get()
        if self.path == "/api/auth":
            configured = self.server.auth.configured()
            return self._json(200, {"configured": configured, "unlocked": bool(
                configured and self.server.auth.key(self._token(), False))})
        if self.path == "/api/settings":
            return self._settings()
        if self.path == "/api/health":  # timed, so it never renews your session
            return self._json(200, self.server.health.snapshot())
        if self.path == "/api/wa":
            return self._whatsapp("overview", {})
        if urlsplit(self.path).path == "/api/wa/qr":
            return self._wa_qr()
        if urlsplit(self.path).path in ("/api/wa/file", "/api/wa/staged"):
            return self._wa_file(urlsplit(self.path).path.endswith("staged"))
        if self.path == "/api/dashboard":
            return self._json(200, dashboard.overview(self.server))
        if self.path in FILES:
            ctype, data = FILES[self.path][1], self.server.assets[self.path]
            self._headers(200, ctype, len(data))
            return self.wfile.write(data)
        if self.path == "/api/version":
            return self._json(200, {"build": self.server.build, "customer": self.server.customer,
                                    "restart_required": source_build() != self.server.build,
                                    "support_whatsapp": support.whatsapp()})
        if urlsplit(self.path).path == "/api/gtasks/callback":
            return self._gtasks_callback()
        if self.path == "/api/gtasks/tasks":
            try:
                return self._json(200, gtasks.tasks(self.server.store.directory, now_sg().strftime("%Y-%m-%d")))
            except gtasks.GTasksError as err:
                return self._error(err.code, str(err))
        if self.path == "/api/licence":
            if not licence.status(self.server.store.directory)["valid"]:
                licence.refresh(self.server.store.directory)
            return self._json(200, licence.status(self.server.store.directory))
        if self.path == "/api/chatgpt":
            return self._json(200, dict(cloudai.status(self.server.store.directory), customer=bool(self.server.customer)))
        if self.path == "/api/web":
            provider = self.server.web.provider()
            return self._json(200, {"provider": provider.label if provider else None,
                                    "name": provider.name if provider else None})
        if self.path == "/api/brain":
            return self._brain(lambda: (200, self.server.brain.status()))
        if self.path == "/api/voice":
            return self._json(200, self.server.voice.status())
        if self.path == "/api/status":
            return self._json(200, self.server.engine.status())
        if self.path == "/api/conversations":
            return self._json(200, self.server.store.list())
        if self.path == "/api/memory":
            def listing():
                data = self.server.memory.all()
                data["items"] = [dict(m, withheld=bool(blocked_reason(m["text"])),
                                      waiting=not memory_approved(m))
                                 for m in data["items"]]
                return 200, data
            return self._memory(listing)
        if self.path == "/api/briefing":
            return self._tasks(lambda: (200, dict(
                briefing.build(self.server.tasks.list()), schedule=self.server.schedule.get())))
        if self.path == "/api/tasks":
            return self._tasks(lambda: (200, {
                "tasks": self.server.tasks.list(),
                "now": now_sg().strftime("%Y-%m-%dT%H:%M")}))
        cid = self._conversation_id()
        conversation = self.server.store.get(cid) if cid else None
        if conversation:
            return self._json(200, conversation)
        self._error(404, "Not found.")

    def do_POST(self):
        if not self._may_change():
            return
        if urlsplit(self.path).path == "/api/voice/transcribe":
            return self._transcribe()
        if urlsplit(self.path).path.startswith("/api/second"):
            return self._second_post()
        if urlsplit(self.path).path == "/api/wa/attach":
            return self._wa_attach()
        if urlsplit(self.path).path == "/api/licence/customer":
            body = self._body()
            if body is None:
                return
            try:
                licence.set_customer(self.server.store.directory, body.get("customer_id"))
                licence.refresh(self.server.store.directory)
                return self._json(200, licence.status(self.server.store.directory))
            except licence.LicenceError as err:
                return self._error(err.code, str(err))
        if urlsplit(self.path).path == "/api/licence/activate":
            body = self._body()
            if body is None:
                return
            try:
                return self._json(200, licence.activate(self.server.store.directory, body.get("code")))
            except licence.LicenceError as err:
                return self._error(err.code, str(err))
        body = self._body()
        if body is None:
            return
        if self.path == "/api/auth/login":
            return self._login(body)
        if self.path == "/api/auth/logout":
            return self._logout()
        service = re.fullmatch(r"/api/(cal|mail|mcp|auto|inbox|notes|backup|accounts)/([a-z]+)", self.path)
        if service:
            return self._connected(service.group(1), service.group(2), body)
        if self.path.startswith("/api/setup/"):
            return self._setup(self.path[len("/api/setup/"):], body)
        if self.path.startswith("/api/remote/"):
            return self._remote(self.path[len("/api/remote/"):], body)
        if self.path.startswith("/api/health/"):
            return self._health(self.path[len("/api/health/"):], body)
        if self.path.startswith("/api/wa/"):
            return self._whatsapp(self.path[len("/api/wa/"):], body)
        if self.path == "/api/web/prepare":
            return self._web_prepare(body)
        if self.path == "/api/gtasks/start":
            try:
                return self._json(200, {"url": gtasks.start(self.server.store.directory, self.server.server_address[1],
                                                           write=body.get("write") is True)})
            except gtasks.GTasksError as err:
                return self._error(err.code, str(err))
        if self.path in ("/api/gtasks/update", "/api/gtasks/delete"):
            if body.get("confirmed") is not True:  # the page asks you first; nothing changes without that
                return self._error(400, "Confirm the change first.")
            try:
                if self.path.endswith("update"):
                    done = gtasks.update(self.server.store.directory, body.get("list_id"), body.get("id"),
                                         body.get("title"), body.get("due"), body.get("notes"))
                else:
                    done = gtasks.delete(self.server.store.directory, body.get("list_id"), body.get("id"))
                return self._json(200, done)
            except gtasks.GTasksError as err:
                return self._error(err.code, str(err))
        if self.path == "/api/chatgpt":
            try:
                return self._json(200, {"reply": cloudai.ask(self.server.store.directory, body.get("message"))})
            except cloudai.CloudError as err:
                return self._error(err.code, str(err))
        if self.path.startswith("/api/brain/"):
            return self._brain_post(body)
        if self.path == "/api/voice/speak":
            return self._speak(body)
        if self.path == "/api/conversations":
            return self._json(201, self.server.store.create())
        if self.path == "/api/chat":
            return self._chat(body)
        if self.path == "/api/memory/command":
            return self._memory_command(body)
        if self.path == "/api/memory":
            return self._add_memory(body)
        if self.path == "/api/briefing/summary":
            return self._briefing_summary(body)
        if self.path == "/api/briefing/schedule":
            return self._tasks(lambda: (200, self.server.schedule.set(
                body.get("enabled"), body.get("time"))))
        snooze = re.fullmatch(r"/api/tasks/([0-9a-f]{32})/snooze", self.path)
        if snooze:
            return self._tasks(lambda: (200, self.server.tasks.snooze(
                snooze.group(1), body.get("for"))))
        if self.path == "/api/tasks/parse":
            return self._parse_task(body)
        if self.path == "/api/tasks":
            return self._tasks(lambda: (201, self.server.tasks.create(body)))
        self._error(404, "Not found.")

    def do_PATCH(self):
        if not self._may_change():
            return
        body = self._body()
        if body is None:
            return
        task_id = self._item_id("tasks")
        if task_id:
            return self._tasks(lambda: (200, self.server.tasks.update(task_id, body)))
        memory_id = self._item_id("memory")
        if memory_id:
            return self._memory(lambda: (200, self.server.memory.update(memory_id, body)))
        if self.path == "/api/memory-settings":
            if not isinstance(body.get("enabled"), bool):
                return self._error(400, "enabled must be true or false.")
            return self._memory(
                lambda: (self.server.memory.set_enabled(body["enabled"]), (200, {"ok": True}))[1])
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            return self._error(400, "Title is required.")
        cid = self._conversation_id()
        if cid and self.server.store.rename(cid, title.strip()):
            return self._json(200, {"ok": True})
        self._error(404, "Not found.")

    def do_DELETE(self):
        if not self._may_change():
            return
        folder_id = self._item_id("brain")
        if folder_id and folder_id.isdigit():
            return self._brain(
                lambda: (self.server.brain.remove_folder(int(folder_id)), (200, {"ok": True}))[1])
        task_id = self._item_id("tasks")
        if task_id:
            return self._tasks(lambda: (self.server.tasks.delete(task_id), (200, {"ok": True}))[1])
        memory_id = self._item_id("memory")
        if memory_id:
            return self._memory(
                lambda: (self.server.memory.delete(memory_id), (200, {"ok": True}))[1])
        cid = self._conversation_id()
        if cid and self.server.store.delete(cid):
            return self._json(200, {"ok": True})
        self._error(404, "Not found.")

    def _chat(self, body):
        text, cid = body.get("message"), body.get("conversation_id")
        if "web_query" in body and getattr(self, "paired", None):
            return self._error(403, "Web search can only be used on the NOVA computer itself.")
        if not isinstance(text, str) or not text.strip():
            return self._error(400, "Type a message first.")
        if len(text) > config.MAX_MESSAGE_CHARS:
            return self._error(400, "Message is too long (limit %d characters)."
                               % config.MAX_MESSAGE_CHARS)
        conversation = self.server.store.get(cid) if isinstance(cid, str) else None
        if conversation is None:
            return self._error(404, "Conversation not found.")
        text = text.strip()
        if estimate_tokens(text) > history_budget():
            return self._error(400, "That message is too long for the model to read in full. "
                                    "Split it into smaller parts.")
        if not self.server.generating.acquire(blocking=False):
            return self._error(409, "NOVA is still answering. Wait or press Stop.")
        try:
            if isinstance(body.get("web_query"), str):
                return self._web_answer(cid, text, body["web_query"].strip())
            if briefing.wants(text):  # answered from your tasks, without the model
                chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
                try:
                    reply = briefing.as_text(briefing.build(self.server.tasks.list()), chinese)
                except TaskError as err:
                    reply = str(err)
                else:
                    reply += self._inbox_line(chinese)
                return self._stream_reply(cid, None, text, sources=[], fixed=reply,
                                          origin="briefing")
            if EMAIL_ASK.search(text) and not body.get("brain") is True:
                chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
                return self._stream_reply(cid, None, text, sources=[], fixed=self._email_answer(chinese),
                                          origin="mail")
            if body.get("brain") is True and not self.server.customer:
                return self._brain_answer(cid, text, body.get("workspace") or "personal",
                                          conversation["messages"])
            try:
                memories = self.server.memory.relevant(text)
            except MemoryError_:
                memories = []  # a damaged memory file must not stop chat
            prompt, dropped = build_prompt(conversation["messages"], text, memories, self.server.preferences.style_note())
            self._stream_reply(cid, prompt, text, dropped, len(memories), used=memories)
        finally:
            self.server.generating.release()

    def _brain_answer(self, cid, text, workspace, history):
        """Answer from one workspace only. No memories or earlier answers are added."""
        try:
            name = self.server.workspaces.name(workspace)
            brain = self.server.workspaces.brain(workspace)
            notes = self._notes(workspace)
            has_folders = bool(brain.status()["folders"])
        except knowledge.BrainError as err:
            return self._error(err.code, str(err))
        results, earlier = [], []
        if has_folders or notes:
            earlier = knowledge.earlier_questions(history, text, workspace)
            asked = " ".join([text] + earlier)
            also = knowledge.expand(self.server.engine, asked[:600])
            results = brain.search(asked, also=also, notes=notes)
        if results:
            prompt = knowledge.build_question(text, results, earlier)
            prompt[0]["content"] += language_note(text)
            return self._stream_reply(cid, prompt, text, sources=knowledge.sources(results, name),
                                      origin="documents", workspace=workspace)
        if not (has_folders or notes):
            fixed = knowledge.NO_FOLDERS % name
        else:  # nothing relevant: say so without asking the model to improvise
            fixed = (knowledge.NOT_FOUND_ZH if re.search(r"[\u4e00-\u9fff]", text)
                     else knowledge.NOT_FOUND)
        self._stream_reply(cid, None, text, sources=[], fixed=fixed, origin="documents",
                           workspace=workspace)

    def _stream_reply(self, cid, prompt, text, dropped=0, memories=0, sources=None, fixed=None,
                      origin=None, workspace=None, checked_against=None, used=()):
        """Send newline-delimited JSON events: info?, delta*, then done or error."""
        self._headers(200, "application/x-ndjson")
        reply, complete, truncated = [], False, False
        chunks = (c for c in [fixed]) if fixed else self.server.engine.stream_chat(prompt)
        if checked_against and not fixed:  # an answer from web pages
            chunks = websearch.with_caution(websearch.guard(chunks, text), checked_against, text)

        def emit(event):
            self.wfile.write((json.dumps(event) + "\n").encode())
            self.wfile.flush()

        try:
            try:
                if dropped or memories or sources is not None:
                    info = {"type": "info", "dropped": dropped, "memories": memories,
                            "used": [{"text": m["text"], "source": m["source"],
                                      "date": m["updated"][:10]} for m in used]}
                    if sources is not None:
                        info["sources"], info["origin"] = sources, origin
                    emit(info)
                for chunk in chunks:
                    if chunk is TRUNCATED:
                        truncated = True
                        continue
                    reply.append(chunk)
                    emit({"type": "delta", "text": chunk})
                complete = True
            except EngineError as err:
                emit({"type": "error", "message": str(err)})
            finally:
                chunks.close()  # stops the model if the browser went away
                if reply and sources and origin == "documents":
                    used = knowledge.cited("".join(reply), len(sources))
                    sources = [dict(s, cited=s["n"] in used) for s in sources]
                if reply:
                    # Saved before "done" so the browser's refresh sees it.
                    self.server.store.add_exchange(
                        cid, text, "".join(reply), complete, truncated, sources,
                        origin or ("memory" if memories else None), workspace)
            if complete:
                if not reply:
                    emit({"type": "error", "message": "The model returned an empty reply."})
                else:
                    done = {"type": "done", "truncated": truncated}
                    if sources and origin == "documents":
                        done["sources"] = sources
                    emit(done)
        except (BrokenPipeError, ConnectionResetError):
            pass  # user pressed Stop or closed the tab


RESTART = 75  # the app starts NOVA again when it exits with this


def choose_folder():
    """Show the system's folder picker. Returns "" if cancelled."""
    try:
        return platforms.choose_folder()
    except OSError:
        raise knowledge.BrainError("Could not open the folder picker. Type the path instead.", 502)


def main():
    os.umask(0o077)  # everything NOVA creates is readable by this user only
    try:
        platforms.private_folder(config.DATA_DIR)  # Windows; macOS is handled just below
    except OSError as err:
        raise SystemExit("NOVA won't start: it could not make its data folder private (%s)." % err)
    lock_down(config.DATA_DIR, config.LOG_DIR)
    engine = OllamaEngine(config.OLLAMA_URL, config.MODEL,
                          config.CONTEXT_TOKENS, config.MAX_REPLY_TOKENS)
    # A restore you asked for happens now, before anything opens the files.
    instance = backup.only_instance(config.DATA_DIR)  # held until NOVA stops
    if instance is not None:
        restored = backup.apply_pending(config.DATA_DIR)
        if restored:
            print(restored, flush=True)
    try:
        server = NovaServer((config.HOST, config.PORT), engine, Store(config.DATA_DIR),
                            notify=show_notification)
    except OSError:
        raise SystemExit("Port %d is busy. Set NOVA_PORT to another number and start again." % config.PORT)
    data = server.store.directory
    start_reminders(server.tasks, also=lambda: server.schedule.send_if_due(
        server.tasks, show_notification),
        may=lambda: server.installation.may_schedule() and not vault.locked(data))
    if vault.locked(data):
        print("Your data is encrypted: reminders start once you unlock NOVA.", flush=True)
        if server.installation.may_schedule():
            show_notification("NOVA", "Locked", "Unlock NOVA to get your reminders")
    server.studio.start()
    server.notifier.start()
    if not server.customer:
        server.bridge.runner.run()  # reconnects the accounts you connected before
    server.backups.start(lambda: server.studio.key)
    scheduling, why = server.installation.scheduling()
    if scheduling:
        print("Task reminders and automations work only while this window stays open.", flush=True)
        print("Scheduled automations start after you first unlock NOVA.", flush=True)
    else:
        print("No reminders or scheduled automations here. %s" % why, flush=True)
    from . import gateway  # imports this module, so only once it is loaded
    gateway.start(server)
    print("NOVA is at http://%s:%d/  (model: %s). Ctrl+C to stop."
          % (config.HOST, config.PORT, config.MODEL), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.setup.stop()
        server.server_close()
    if server.restart:
        raise SystemExit(RESTART)


if __name__ == "__main__":
    main()
