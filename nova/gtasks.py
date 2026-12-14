"""Read-only Google Tasks, through a Google sign-in you do yourself.

Off until you save your own (free) Google client ID and sign in. NOVA asks only for the read-only Tasks permission,
contacts only Google's sign-in and Tasks hosts, never follows redirects, stores the client and sign-in token encrypted
on this computer, and never shows them again. Task titles come from you, but are still shown as plain text only.
"""
import base64
import hashlib
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from . import vault
from .auth import AuthError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://tasks.googleapis.com/tasks/v1"
SCOPE = "https://www.googleapis.com/auth/tasks.readonly"
SCOPE_WRITE = "https://www.googleapis.com/auth/tasks"  # only asked for when you turn editing on
FILE = "gtasks.json"
SCOPE_CALENDAR = "https://www.googleapis.com/auth/calendar.readonly"
CALENDAR_FILE = "gcalendar.json"  # the Calendar sign-in is kept apart, so disconnecting one keeps the other
CLIENT_ID = re.compile(r"[0-9A-Za-z._-]{10,200}\.apps\.googleusercontent\.com")
SECRET = re.compile(r"[0-9A-Za-z_-]{8,200}")
PENDING_SECONDS = 600
TIMEOUT = 30
MAX_BYTES = 2_000_000
_pending = {}  # state -> (verifier, redirect, expires)


class GTasksError(Exception):
    def __init__(self, message, code=502):
        super().__init__(message)
        self.code = code


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect())


def _load(data_dir):
    try:
        return json.loads(vault.read_text(Path(data_dir) / FILE))
    except (OSError, ValueError, AuthError, vault.Locked):
        return {}


def _store(data_dir, value):
    vault.write(Path(data_dir) / FILE, json.dumps(value).encode("utf-8"))


def status(data_dir):
    saved = _load(data_dir)
    return {"has_client": bool(saved.get("client_id")), "connected": bool(saved.get("refresh_token")),
            "can_change": bool(saved.get("refresh_token")) and saved.get("write") is True}


def save_client(data_dir, client_id, client_secret):
    client_id, client_secret = str(client_id or "").strip(), str(client_secret or "").strip()
    if not CLIENT_ID.fullmatch(client_id):
        raise GTasksError("That does not look like a Google client ID. It ends in .apps.googleusercontent.com.", 400)
    if not SECRET.fullmatch(client_secret):
        raise GTasksError("That does not look like a Google client secret.", 400)
    _store(data_dir, {"client_id": client_id, "client_secret": client_secret})


def remove(data_dir):
    try:
        (Path(data_dir) / FILE).unlink()
    except FileNotFoundError:
        pass


def start(data_dir, port, write=False, calendar=False):
    """The Google page to open. The return address is NOVA itself on this computer."""
    saved = _load(data_dir)
    if not saved.get("client_id"):
        raise GTasksError("Save your Google client ID first.", 409)
    now = time.time()
    for state in [s for s, v in _pending.items() if v[2] < now]:
        del _pending[state]
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    redirect = "http://127.0.0.1:%d/api/gtasks/callback" % int(port)
    _pending[state] = (verifier, redirect, now + PENDING_SECONDS, "calendar" if calendar else bool(write))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urllib.parse.urlencode({
        "client_id": saved["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE_CALENDAR if calendar else SCOPE_WRITE if write else SCOPE,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    return AUTH_URL + "?" + query


def _post_form(url, fields):
    request = urllib.request.Request(url, urllib.parse.urlencode(fields).encode(), {
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "NOVA-local-assistant"})
    return _send(request)


def _send(request):
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as err:
        if err.code in (400, 401):
            raise GTasksError("Google refused the sign-in. Connect again in Setup.", 401)
        reason = ""
        try:  # Google says why (for example the Tasks API is not turned on); show only its short text
            detail = json.loads(err.read(20000)).get("error", {})
            reason = str(detail.get("message") if isinstance(detail, dict) else detail)[:200]
        except Exception:
            pass
        raise GTasksError("Google answered with an error (%d)%s" % (err.code, ": " + reason if reason else "."))
    except (urllib.error.URLError, OSError):
        raise GTasksError("Could not reach Google. Check your internet connection.")
    if len(raw) > MAX_BYTES:
        raise GTasksError("Google's answer was too large.")
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise GTasksError("Google's answer could not be read.")


def finish(data_dir, state, code):
    """Called when Google sends you back. The state proves this sign-in began in NOVA."""
    entry = _pending.pop(str(state or ""), None)
    if not entry or entry[2] < time.time() or not code:
        raise GTasksError("This sign-in link has expired. Start again in Setup.", 400)
    saved = _load(data_dir)
    if not saved.get("client_id"):
        raise GTasksError("Save your Google client ID first.", 409)
    answer = _post_form(TOKEN_URL, {
        "client_id": saved["client_id"], "client_secret": saved.get("client_secret", ""), "code": code,
        "code_verifier": entry[0], "redirect_uri": entry[1], "grant_type": "authorization_code"})
    refresh = answer.get("refresh_token") if isinstance(answer, dict) else None
    if not refresh:
        raise GTasksError("Google did not give a lasting sign-in. Try again.", 502)
    granted = str(answer.get("scope") or "").split()
    if entry[3] == "calendar":
        if SCOPE_CALENDAR not in granted:
            raise GTasksError("The calendar permission wasn't ticked, so nothing was connected.", 400)
        vault.write(Path(data_dir) / CALENDAR_FILE, json.dumps({"refresh_token": refresh}).encode("utf-8"))
        return "calendar"
    saved["refresh_token"] = refresh
    saved["write"] = bool(entry[3]) and SCOPE_WRITE in granted  # editing is on only if Google really granted it
    _store(data_dir, saved)


def _access(saved):
    answer = _post_form(TOKEN_URL, {
        "client_id": saved["client_id"], "client_secret": saved.get("client_secret", ""),
        "refresh_token": saved["refresh_token"], "grant_type": "refresh_token"})
    token = answer.get("access_token") if isinstance(answer, dict) else None
    if not token:
        raise GTasksError("Google did not accept the saved sign-in. Connect again in Setup.", 401)
    return token


def calendar_access(data_dir):
    """A short-lived token for reading Google Calendar."""
    try:
        refresh = json.loads(vault.read_text(Path(data_dir) / CALENDAR_FILE))["refresh_token"]
    except (OSError, ValueError, KeyError, TypeError, AuthError, vault.Locked):
        raise GTasksError("Google Calendar is not connected, or NOVA is locked.", 409)
    return _access(dict(_load(data_dir), refresh_token=refresh))


def forget_calendar(data_dir):
    try:
        (Path(data_dir) / CALENDAR_FILE).unlink()
    except FileNotFoundError:
        pass


def _get(token, path, query=None, method="GET", body=None):
    url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
    headers = {"Authorization": "Bearer " + token, "User-Agent": "NOVA-local-assistant"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    return _send(urllib.request.Request(url, data, headers, method=method))


def tasks(data_dir, today, horizon_days=14):
    """Open tasks from every list, grouped by when they are due. `today` is a YYYY-MM-DD string."""
    saved = _load(data_dir)
    if not saved.get("refresh_token"):
        raise GTasksError("Google Tasks is not connected. Connect it in Setup.", 409)
    token = _access(saved)
    lists = _get(token, "/users/@me/lists", {"maxResults": 100}).get("items") or []
    day = datetime.strptime(today, "%Y-%m-%d")
    last = (day + timedelta(days=horizon_days)).strftime("%Y-%m-%d")
    found = []
    for tasklist in lists[:30]:
        listing = _get(token, "/lists/%s/tasks" % urllib.parse.quote(str(tasklist.get("id", "")), safe=""),
                       {"showCompleted": "false", "showHidden": "false", "maxResults": 100})
        for item in listing.get("items") or []:
            if item.get("status") == "completed" or not str(item.get("title") or "").strip():
                continue
            due = str(item.get("due") or "")[:10]
            if due and due > last:
                continue
            found.append({"id": str(item.get("id", "")), "list_id": str(tasklist.get("id", "")), "title": str(item["title"]).strip()[:300],
                          "list": str(tasklist.get("title") or "")[:100], "due": due,
                          "notes": str(item.get("notes") or "")[:500]})
    found.sort(key=lambda t: (t["due"] or "9999", t["title"].casefold()))
    return {"today_date": today, "tasks": found[:200], "can_change": saved.get("write") is True}


_ID = re.compile(r"[A-Za-z0-9_-]{1,200}")


def _writable(data_dir, list_id, task_id):
    saved = _load(data_dir)
    if not saved.get("refresh_token"):
        raise GTasksError("Google Tasks is not connected. Connect it in Setup.", 409)
    if saved.get("write") is not True:
        raise GTasksError("Editing is off. Turn it on in Setup & updates (Google Tasks).", 403)
    if not _ID.fullmatch(str(list_id or "")) or not _ID.fullmatch(str(task_id or "")):
        raise GTasksError("That task could not be found.", 400)
    return saved


def update(data_dir, list_id, task_id, title, due, notes):
    """Change one task. The page shows the change and asks first; this still refuses anything malformed."""
    saved = _writable(data_dir, list_id, task_id)
    title, notes, due = str(title or "").strip(), str(notes or "").strip(), str(due or "").strip()
    if not 0 < len(title) <= 300:
        raise GTasksError("Give the task a title of up to 300 characters.", 400)
    if len(notes) > 500:
        raise GTasksError("Notes can be up to 500 characters.", 400)
    if due:
        try:
            datetime.strptime(due, "%Y-%m-%d")
        except ValueError:
            raise GTasksError("The date must look like 2026-12-31.", 400)
    token = _access(saved)
    _get(token, "/lists/%s/tasks/%s" % (list_id, task_id), method="PATCH",
         body={"title": title, "notes": notes, "due": due + "T00:00:00.000Z" if due else None})
    return {"ok": True}


def delete(data_dir, list_id, task_id):
    saved = _writable(data_dir, list_id, task_id)
    _get(_access(saved), "/lists/%s/tasks/%s" % (list_id, task_id), method="DELETE")
    return {"ok": True}


def set_read_only(data_dir):
    saved = _load(data_dir)
    if saved:
        saved["write"] = False
        _store(data_dir, saved)
