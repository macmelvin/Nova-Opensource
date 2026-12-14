"""Connect email and Apple Calendar from the NOVA window, without a terminal.

Same rules as `python3 -m nova.connect`, plus:
- every change asks for your passcode again, even when you are signed in;
- it only works from this computer, never from a remote device;
- an account starts read-only; sending and calendar changes are separate, explicit steps;
- a password goes to the macOS Keychain (or Windows Credential Manager), never to a NOVA file.
"""
import imaplib
import re
import smtplib

from . import calendars, cloudai, connections, gcalendar, gtasks, mail, platforms, websearch
from .auth import AuthError

LOCAL = ("127.0.0.1", "::1")
PROVIDERS = {
    "gmail.com": ("imap.gmail.com", "smtp.gmail.com", "Gmail",
                  "Turn on 2-Step Verification, then make an app password at "
                  "https://myaccount.google.com/apppasswords"),
    "googlemail.com": ("imap.gmail.com", "smtp.gmail.com", "Gmail", ""),
    "icloud.com": ("imap.mail.me.com", "smtp.mail.me.com", "iCloud",
                   "Make an app-specific password at https://account.apple.com (Sign-In and Security)."),
    "me.com": ("imap.mail.me.com", "smtp.mail.me.com", "iCloud", ""),
    "yahoo.com": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com", "Yahoo",
                  "Make an app password in Yahoo Account Security."),
}
# Microsoft refuses passwords and app passwords for these, and NOVA has no Microsoft sign-in.
OUTLOOK_DOMAINS = ("outlook.com", "hotmail.com", "live.com", "msn.com")
FORWARD_OUTLOOK = ("Outlook, Hotmail and Live addresses can't be connected directly: Microsoft no longer accepts "
                   "passwords from apps like NOVA. Forward your Outlook mail to Gmail instead; the steps are "
                   "under \"Outlook, Hotmail or Live\" on this page.")
ADDRESS = re.compile(r"[^@\s\"\\]+@[^@\s\"\\]+\.[^@\s\"\\]+")
HOST = re.compile(r"[A-Za-z0-9.-]{3,100}")


class Accounts:
    def __init__(self, server, imap=imaplib.IMAP4_SSL, smtp=smtplib.SMTP_SSL,
                 calendar=calendars.AppleCalendar):
        self.server, self.imap, self.smtp, self.calendar = server, imap, smtp, calendar

    @property
    def data(self):
        return self.server.store.directory

    def protection(self):
        """Why real accounts can't be connected yet, or an empty string."""
        from .server import filevault_status
        if not platforms.is_mac():
            return ("Real email and calendar accounts can only be connected on a Mac for now: "
                    "NOVA can't confirm disk encryption on this system.")
        if filevault_status() != "On":
            return "First turn on FileVault (System Settings › Privacy & Security)."
        return ""

    def status(self):
        saved = connections.load(self.data)
        apple = saved["calendar"]
        provider = self.server.web.provider()
        return {"blocked": self.protection(),
                "search": {"provider": provider.label if provider else "off",
                           "has_key": bool(websearch.tavily_key(self.data))},
                "openai": cloudai.status(self.data),
                "gtasks": gtasks.status(self.data),
                "mail": [{"address": a["address"], "can_send": a.get("allow_send") is True,
                          "can_delete": a.get("allow_delete") is True}
                         for a in saved["mail"]],
                "calendar": {"source": apple.get("source", "apple"),
                             "can_change": apple.get("allow_changes") is True} if apple else None}

    def _confirm(self, passcode):
        """Ask for the passcode again, with the same slow-down on wrong guesses as signing in."""
        auth = self.server.auth
        try:
            auth.logout(auth.login(passcode))
        except AuthError as err:
            raise AuthError(str(err), 403 if err.code == 401 else err.code)

    def _save(self, saved):
        connections.save(self.data, saved)
        mail_now = mail.ImapMail(saved["mail"], connections.read_password, self.imap, self.smtp) \
            if saved["mail"] else mail.DemoMail()
        apple = saved["calendar"]
        if apple and apple.get("source") == "google":
            calendar_now = gcalendar.GoogleCalendar(self.data)
        elif apple:
            calendar_now = self.calendar(writable=apple.get("allow_changes") is True)
        else:
            calendar_now = calendars.NoCalendar() if saved["mail"] else calendars.DemoCalendar()
        self.server.mail.connector, self.server.calendar.connector = mail_now, calendar_now
        return self.status()

    def _guard(self, body):
        blocked = self.protection()
        if blocked:
            raise mail.MailError(blocked, 403)
        self._confirm(body.get("passcode"))

    def add_email(self, body):
        self._guard(body)
        address = str(body.get("address") or "").strip()
        if not ADDRESS.fullmatch(address):
            raise mail.MailError("That doesn't look like an email address.", 400)
        domain = address.rsplit("@", 1)[1].lower()
        if domain in OUTLOOK_DOMAINS:
            raise mail.MailError(FORWARD_OUTLOOK, 400)
        known = PROVIDERS.get(domain)
        imap_host = known[0] if known else str(body.get("imap_host") or "").strip()
        smtp_host = known[1] if known else str(body.get("smtp_host") or "").strip()
        if not (HOST.fullmatch(imap_host) and HOST.fullmatch(smtp_host)):
            raise mail.MailError("NOVA doesn't know this provider. Enter its IMAP and SMTP server names.", 400)
        password = str(body.get("password") or "").replace(" ", "")
        if not password:
            raise mail.MailError("Enter the app password (not your normal password).", 400)
        account = {"address": address, "label": address, "imap_host": imap_host, "imap_port": 993,
                   "smtp_host": smtp_host, "smtp_port": 587 if smtp_host == "smtp-mail.outlook.com" else 465,
                   "allow_send": False, "allow_delete": False}
        try:
            mail._imap(account, password, self.imap).logout()
        except mail.MailError as err:
            if known and known[2] == "Gmail" and err.code == 502 and "refused" in str(err):
                raise mail.MailError("Google refused the sign-in. Use a 16-letter app password, not your Google "
                                     "password, and check that 2-Step Verification is on.", 502)
            raise
        try:
            connections.store_password(address, password)
        except connections.ConnectionsError as err:
            raise mail.MailError(str(err), 500)
        saved = connections.load(self.data)
        saved["mail"] = [a for a in saved["mail"] if a["address"] != address] + [account]
        return self._save(saved)

    def add_calendar(self, body):
        self._guard(body)
        try:
            self.calendar().check_access()
        except calendars.CalendarError as err:
            raise calendars.CalendarError(str(err), err.code)
        saved = connections.load(self.data)
        saved["calendar"] = {"source": "apple", "allow_changes": False}
        return self._save(saved)

    def google_calendar(self, body):
        """The Google page to sign in on. Nothing changes until Google sends you back."""
        self._guard(body)
        try:
            return {"url": gtasks.start(self.data, self.server.server_address[1], calendar=True)}
        except gtasks.GTasksError as err:
            raise mail.MailError(str(err), err.code)

    def use_google_calendar(self):
        saved = connections.load(self.data)
        saved["calendar"] = {"source": "google", "allow_changes": False}
        self._save(saved)

    def widen(self, body, what):
        self._guard(body)
        if body.get("approved") is not True:
            raise mail.MailError("Tick the box to confirm.", 400)
        saved = connections.load(self.data)
        if what == "calendar":
            if not saved["calendar"]:
                raise mail.MailError("Apple Calendar isn't connected.", 404)
            if saved["calendar"].get("source") == "google":
                raise mail.MailError("Google Calendar is read-only in NOVA.", 400)
            saved["calendar"]["allow_changes"] = True
        else:
            account = next((a for a in saved["mail"] if a["address"] == body.get("address")), None)
            if not account:
                raise mail.MailError("That account isn't connected.", 404)
            account["allow_delete" if what == "delete" else "allow_send"] = True
        return self._save(saved)

    def read_only(self, body):
        """Taking permission away needs no passcode: it can only make things safer."""
        saved = connections.load(self.data)
        for account in saved["mail"]:
            account["allow_send"] = False
            account["allow_delete"] = False
        if saved["calendar"]:
            saved["calendar"]["allow_changes"] = False
        return self._save(saved)

    def remove(self, body):
        target = body.get("target")
        saved = connections.load(self.data)
        if target == "calendar":
            saved["calendar"] = None
            gtasks.forget_calendar(self.data)
        elif any(a["address"] == target for a in saved["mail"]):
            connections.delete_password(target)
            saved["mail"] = [a for a in saved["mail"] if a["address"] != target]
        else:
            raise mail.MailError("That isn't connected.", 404)
        return self._save(saved)


def handle(accounts, operation, body, local):
    if operation == "status":
        return accounts.status()
    if not local:
        raise mail.MailError("Accounts can only be changed from the computer NOVA runs on.", 403)
    if operation == "email":
        return accounts.add_email(body)
    if operation == "calendar":
        return accounts.add_calendar(body)
    if operation == "gcalendar":
        if accounts.server.customer:
            raise mail.MailError("This is not part of this edition of NOVA.", 403)
        return accounts.google_calendar(body)
    if operation == "allowsending":
        return accounts.widen(body, "mail")
    if operation == "allowdelete":
        return accounts.widen(body, "delete")
    if operation == "allowchanges":
        return accounts.widen(body, "calendar")
    if operation == "readonly":
        return accounts.read_only(body)
    if operation == "remove":
        return accounts.remove(body)
    if operation == "searchkey":
        accounts._confirm(body.get("passcode"))
        websearch.save_key(accounts.data, body.get("key"))
        return accounts.status()
    if operation in ("gtasksclient", "gtasksremove", "gtasksreadonly") and accounts.server.customer:
        raise mail.MailError("This is not part of this edition of NOVA.", 403)
    if operation == "gtasksclient":
        accounts._confirm(body.get("passcode"))
        try:
            gtasks.save_client(accounts.data, body.get("client_id"), body.get("client_secret"))
        except gtasks.GTasksError as err:
            raise mail.MailError(str(err), err.code)
        return accounts.status()
    if operation == "gtasksreadonly":
        gtasks.set_read_only(accounts.data)
        return accounts.status()
    if operation == "gtasksremove":
        gtasks.remove(accounts.data)
        return accounts.status()
    if operation in ("openaikey", "openaikeyremove") and accounts.server.customer:
        raise mail.MailError("This is not part of this edition of NOVA.", 403)
    if operation == "openaikey":
        accounts._confirm(body.get("passcode"))
        try:
            cloudai.save(accounts.data, body.get("key"), body.get("model"))
        except cloudai.CloudError as err:
            raise mail.MailError(str(err), err.code)
        return accounts.status()
    if operation == "openaikeyremove":
        cloudai.remove(accounts.data)
        return accounts.status()
    if operation == "searchkeyremove":
        websearch.remove_key(accounts.data)
        return accounts.status()
    raise mail.MailError("Unknown request.", 404)
