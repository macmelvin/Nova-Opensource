"""Read-only Google Calendar, using the same Google client you made for Google Tasks.

It has its own sign-in, asks only for the read-only Calendar permission, and contacts only Google's sign-in and
Calendar hosts (redirects are never followed). The sign-in token is stored encrypted on this computer. Event text
is written by other people too, so it is only ever data: it is shown, never obeyed.
"""
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from . import gtasks
from .calendars import FORMAT, ZONE, CalendarError

API = "https://www.googleapis.com/calendar/v3"
KEEP = 60  # seconds: several screens ask for the same days at once
MAX_CALENDARS = 20


def _fetch(token, path, query):
    request = urllib.request.Request(API + path + "?" + urllib.parse.urlencode(query),
                                     headers={"Authorization": "Bearer " + token, "User-Agent": "NOVA-local-assistant"})
    return gtasks._send(request)


def _moment(value):
    """A Google time as NOVA's local 'YYYY-MM-DD HH:MM'."""
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(ZONE).strftime(FORMAT)


def _event(item, calendar):
    """One Google event in NOVA's shape, or None when it shouldn't be listed."""
    guests = [g for g in item.get("attendees") or [] if isinstance(g, dict)]
    if item.get("status") == "cancelled" or any(g.get("self") and g.get("responseStatus") == "declined"
                                                for g in guests):
        return None
    start, end = item.get("start") or {}, item.get("end") or {}
    try:
        if start.get("date"):  # all day: Google's end date is the day after the last one
            last = datetime.strptime(end["date"], "%Y-%m-%d") - timedelta(days=1)
            times = (start["date"] + " 00:00", last.strftime("%Y-%m-%d") + " 23:59", True)
        else:
            times = (_moment(start["dateTime"]), _moment(end["dateTime"]), False)
    except (KeyError, ValueError):
        return None
    return {"id": str(item.get("id", ""))[:300], "title": str(item.get("summary") or "(no title)")[:300],
            "start": times[0], "end": times[1], "all_day": times[2],
            "location": str(item.get("location") or "")[:300], "notes": str(item.get("description") or "")[:2000],
            "calendar": calendar, "editable": False, "guests": any(not g.get("self") for g in guests),
            "repeats": bool(item.get("recurringEventId"))}


class GoogleCalendar:
    synthetic = False
    writable = False
    name = "Google Calendar"

    def __init__(self, data_dir, fetch=_fetch):
        self.data, self.fetch, self.kept = data_dir, fetch, {}

    def events(self, start, end):
        wanted = (start.strftime(FORMAT), end.strftime(FORMAT))
        kept = self.kept.get(wanted)
        if kept and time.monotonic() - kept[0] < KEEP:
            return [dict(e) for e in kept[1]]
        try:
            found = self._read(start, end)
        except gtasks.GTasksError as err:
            raise CalendarError(str(err), err.code)
        self.kept = {k: v for k, v in self.kept.items() if time.monotonic() - v[0] < KEEP}
        self.kept[wanted] = (time.monotonic(), found)
        return [dict(e) for e in found]

    def _read(self, start, end):
        token = gtasks.calendar_access(self.data)
        listed = self.fetch(token, "/users/me/calendarList", {"maxResults": 100}).get("items") or []
        chosen = [c for c in listed if c.get("primary") or (c.get("selected") and not c.get("hidden"))]
        window = {"timeMin": start.replace(tzinfo=ZONE).isoformat(), "timeMax": end.replace(tzinfo=ZONE).isoformat(),
                  "singleEvents": "true", "orderBy": "startTime", "maxResults": 250}
        found = []
        for calendar in chosen[:MAX_CALENDARS]:
            path = "/calendars/%s/events" % urllib.parse.quote(str(calendar.get("id", "")), safe="")
            title = str(calendar.get("summaryOverride") or calendar.get("summary") or "")[:100]
            for item in self.fetch(token, path, window).get("items") or []:
                event = _event(item, title)
                if event:
                    found.append(event)
        return found

    def _no(self, *args):
        raise CalendarError("Google Calendar is read-only in NOVA.", 403)

    create = update = cancel = _no
