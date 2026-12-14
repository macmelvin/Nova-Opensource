"""Connect real accounts to NOVA. Run in a terminal: python3 -m nova.connect

  status                      what is connected
  email                       add an email account (read-only)
  calendar                    use Apple Calendar on this Mac (read-only)
  allow-sending ADDRESS       let NOVA send from that account, one approved message at a time
  allow-calendar-changes      let NOVA add, edit and cancel events you approve
  read-only                   withdraw both permissions
  remove ADDRESS|calendar     disconnect and delete the saved password
"""
import getpass
import os
import re
import sys

from . import platforms
from . import calendars, config, connections, mail
from .auth import Auth

PROVIDERS = {
    "gmail.com": ("imap.gmail.com", "smtp.gmail.com"),
    "googlemail.com": ("imap.gmail.com", "smtp.gmail.com"),
    "icloud.com": ("imap.mail.me.com", "smtp.mail.me.com"),
    "me.com": ("imap.mail.me.com", "smtp.mail.me.com"),
    "yahoo.com": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com"),
}


def require_protection():
    """Real messages are only handled on a Mac with an encrypted disk and a NOVA passcode."""
    if not platforms.is_mac():
        raise SystemExit("Real email and calendar accounts can only be connected on a Mac for "
                         "now: NOVA can't confirm disk encryption on this system.")
    from .server import filevault_status
    if not Auth(config.DATA_DIR).configured():
        raise SystemExit("First set a NOVA passcode: python3 -m nova.auth")
    if filevault_status() != "On":
        raise SystemExit("First turn on FileVault (System Settings › Privacy & Security).")


def confirm(question):
    if input(question + " Type yes to continue: ").strip().lower() != "yes":
        raise SystemExit("Nothing changed.")


def add_email(saved):
    require_protection()
    address = input("Email address: ").strip()
    if not re.fullmatch(r"[^@\s\"\\]+@[^@\s\"\\]+\.[^@\s\"\\]+", address):
        raise SystemExit("That doesn't look like an email address.")
    domain = address.rsplit("@", 1)[1].lower()
    if domain in ("outlook.com", "hotmail.com", "live.com", "msn.com"):
        raise SystemExit("Microsoft no longer accepts passwords from apps like NOVA. Forward your Outlook "
                         "mail to Gmail and connect the Gmail address instead.")
    hosts = PROVIDERS.get(domain) or (input("IMAP server: ").strip(), input("SMTP server: ").strip())
    print("Use an app password, not your normal password. Gmail: turn on 2-Step Verification, "
          "then https://myaccount.google.com/apppasswords")
    password = getpass.getpass("App password (hidden): ").replace(" ", "")
    confirm("NOVA will read the inbox of %s on this Mac. It will not send." % address)
    account = {"address": address, "label": address, "imap_host": hosts[0], "imap_port": 993,
               "smtp_host": hosts[1], "smtp_port": 587 if hosts[1] == "smtp-mail.outlook.com" else 465, "allow_send": False, "allow_delete": False}
    try:
        mail.check_login(account, password)
    except mail.MailError as err:
        raise SystemExit("%s Nothing changed." % err)
    connections.store_password(address, password)
    saved["mail"] = [a for a in saved["mail"] if a["address"] != address] + [account]
    print("Connected, read-only.")


def add_calendar(saved):
    require_protection()
    confirm("NOVA will read Apple Calendar on this Mac. macOS will ask you to allow it.")
    try:
        calendars.AppleCalendar().check_access()
    except calendars.CalendarError as err:
        raise SystemExit("%s Nothing changed." % err)
    saved["calendar"] = {"source": "apple", "allow_changes": False}
    print("Connected, read-only.")


def main(argv):
    os.umask(0o077)
    command, target = (argv + ["", ""])[:2]
    saved = connections.load(config.DATA_DIR)
    if command == "email":
        add_email(saved)
    elif command == "calendar":
        add_calendar(saved)
    elif command == "allow-sending":
        account = next((a for a in saved["mail"] if a["address"] == target), None)
        if not account:
            raise SystemExit("That account isn't connected.")
        confirm("NOVA will be able to send from %s, after you approve each message." % target)
        account["allow_send"] = True
    elif command == "allow-calendar-changes":
        if not saved["calendar"]:
            raise SystemExit("Apple Calendar isn't connected.")
        confirm("NOVA will be able to change your calendar, after you approve each change.")
        saved["calendar"]["allow_changes"] = True
    elif command == "read-only":
        for account in saved["mail"]:
            account["allow_send"] = False
            account["allow_delete"] = False
        if saved["calendar"]:
            saved["calendar"]["allow_changes"] = False
    elif command == "remove" and target == "calendar":
        saved["calendar"] = None
    elif command == "remove" and any(a["address"] == target for a in saved["mail"]):
        connections.delete_password(target)
        saved["mail"] = [a for a in saved["mail"] if a["address"] != target]
    elif command in ("", "status"):
        for a in saved["mail"]:
            print("Email    %s  (%s)" % (a["address"], "can send" if a["allow_send"] else "read-only"))
        if not saved["mail"]:
            print("Email    demo data only")
        c = saved["calendar"]
        print("Calendar %s" % ("Apple Calendar (%s)" % ("can change" if c["allow_changes"] else "read-only")
                               if c else "demo data only"))
        print("\n" + __doc__.split("\n\n", 1)[1])
        return
    else:
        raise SystemExit(__doc__)
    connections.save(config.DATA_DIR, saved)
    print("Saved. Restart NOVA to apply.")


if __name__ == "__main__":
    main(sys.argv[1:])
