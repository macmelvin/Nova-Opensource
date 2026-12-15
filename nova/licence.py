"""Monthly licence for the Personal edition.

You issue a code for each customer (and for yourself) with tools/make_licence.py, signed with the same private key as
updates. NOVA checks the signature offline with the public key built into the app. A code names who it is for and the
last day it works. When the last day has passed, NOVA stops working until a new code is pasted in. No data is deleted,
and nothing is sent anywhere.
"""
import base64
import datetime
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import updates
from .auth import write_private

FILE = "licence.json"
WARN_DAYS = 7  # how many days before the last day NOVA starts showing a heads-up
# Where a customer's new code is published each month: one private, unguessable file per customer ID.
SOURCE = "https://licence.scamguardsos.com/licences/%s.txt"
CUSTOMER = re.compile(r"[A-Za-z0-9]{16,40}")
MAX_BYTES = 4096
TIMEOUT = 15
CHECK_EVERY = datetime.timedelta(hours=20)
PREFIX = "NOVA1."
# Still allowed without a licence: version, sign-in, this licence screen, the status page, and backups (so nothing is lost).
OPEN = ("/api/version", "/api/auth", "/api/licence", "/api/status", "/api/settings", "/api/backup")


class LicenceError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _today():
    return datetime.date.today()


def enforced():
    """Only when the app was built with the public key, so development runs are not affected."""
    return updates.public_key() is not None


def _b64(text):
    return base64.urlsafe_b64encode(text).rstrip(b"=").decode("ascii")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make(private_sign, holder, until):
    """Used by tools/make_licence.py: returns the code to give the customer."""
    payload = json.dumps({"to": holder, "until": until}, separators=(",", ":")).encode("utf-8")
    return PREFIX + _b64(payload) + "." + _b64(private_sign(payload))


def check(code, key, today):
    """Return the holder and last day, or raise LicenceError. Pure: no files read."""
    code = str(code or "").strip()
    if not code.startswith(PREFIX) or code.count(".") != 2:
        raise LicenceError("That is not a NOVA licence code.")
    body, signature = code[len(PREFIX):].split(".")
    try:
        payload = _unb64(body)
        sig = _unb64(signature)
        data = json.loads(payload.decode("utf-8"))
        until = datetime.date.fromisoformat(data["until"])
        holder = str(data["to"])
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise LicenceError("That is not a NOVA licence code.")
    if not updates.signed_by(key, payload, sig):
        raise LicenceError("That licence code is not valid for this NOVA.")
    if today > until:
        raise LicenceError("This licence ended on %s. NOVA checks for a renewal by itself; "
                           "if none arrives, ask for a new code." % until.isoformat())
    return holder, until


def status(data_dir, today=None):
    """What the app shows: valid or not, and who for and until when."""
    today = today or _today()
    key = updates.public_key()
    if key is None:
        return {"enforced": False, "valid": True, "holder": "", "until": ""}
    try:
        saved = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))["code"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"enforced": True, "valid": False, "holder": "", "until": "",
                "message": "Paste your NOVA licence code to continue."}
    try:
        holder, until = check(saved, key, today)
    except LicenceError as err:
        return {"enforced": True, "valid": False, "holder": "", "until": "", "message": str(err)}
    left = (until - today).days
    result = {"enforced": True, "valid": True, "holder": holder, "until": until.isoformat(), "days_left": left,
              "message": "Licensed until %s." % until.isoformat()}
    if left <= WARN_DAYS:
        when = "today" if left == 0 else "tomorrow" if left == 1 else "in %d days (%s)" % (left, until.isoformat())
        result["warning"] = "Your NOVA licence ends %s - Contact the support to renew it" % when
    return result


def activate(data_dir, code, today=None):
    key = updates.public_key()
    if key is None:
        raise LicenceError("This copy of NOVA does not use licence codes.", 409)
    check(code, key, today or _today())  # refuses a bad or expired code before it is kept
    saved = _saved(data_dir)
    saved["code"] = str(code).strip()
    write_private(Path(data_dir) / FILE, json.dumps(saved).encode("utf-8"))
    return status(data_dir, today)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect())


def _saved(data_dir):
    try:
        return json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}


def set_customer(data_dir, customer_id):
    """Given once by the customer, from the licence screen. Only the ID is kept, not a name."""
    customer_id = str(customer_id or "").strip()
    if not CUSTOMER.fullmatch(customer_id):
        raise LicenceError("That customer ID is not right. Copy it exactly as it was given to you.")
    saved = _saved(data_dir)
    saved["customer"] = customer_id
    write_private(Path(data_dir) / FILE, json.dumps(saved).encode("utf-8"))


def refresh(data_dir, today=None, now=None, opener=None):
    """Ask the publishing address for this month's code, at most about once a day.

    Only the customer ID is sent (in the address). A code is kept only if it is signed by your key and not expired.
    Returns True if a new code was kept.
    """
    key = updates.public_key()
    saved = _saved(data_dir)
    customer = saved.get("customer")
    if key is None or not customer or not CUSTOMER.fullmatch(customer):
        return False
    now = now or datetime.datetime.now(datetime.timezone.utc)
    last = saved.get("checked")
    if last and now - datetime.datetime.fromisoformat(last) < CHECK_EVERY:
        return False
    saved["checked"] = now.isoformat()
    write_private(Path(data_dir) / FILE, json.dumps(saved).encode("utf-8"))
    request = urllib.request.Request(SOURCE % customer, headers={"User-Agent": "NOVA-licence"})
    try:
        with (opener or _opener.open)(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_BYTES + 1)
    except (urllib.error.URLError, OSError, ValueError):
        return False  # offline or unreachable: keep what there is
    if len(raw) > MAX_BYTES:
        return False
    try:
        code = raw.decode("ascii").strip()
        holder, until = check(code, key, today or _today())
    except (LicenceError, UnicodeDecodeError):
        return False
    saved["code"] = code
    write_private(Path(data_dir) / FILE, json.dumps(saved).encode("utf-8"))
    return True
