"""Monthly licence for the Personal edition.

You issue a code for each customer (and for yourself) with tools/make_licence.py, signed with the same private key as
updates. NOVA checks the signature offline with the public key built into the app. A code names who it is for and the
last day it works. When the last day has passed, NOVA stops working until a new code is pasted in. No data is deleted,
and nothing is sent anywhere.
"""
import base64
import datetime
import json
from pathlib import Path

from . import updates
from .auth import write_private

FILE = "licence.json"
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
        raise LicenceError("This licence ended on %s. Ask for a new code." % until.isoformat())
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
    return {"enforced": True, "valid": True, "holder": holder, "until": until.isoformat(),
            "message": "Licensed until %s." % until.isoformat()}


def activate(data_dir, code, today=None):
    key = updates.public_key()
    if key is None:
        raise LicenceError("This copy of NOVA does not use licence codes.", 409)
    check(code, key, today or _today())  # refuses a bad or expired code before it is kept
    write_private(Path(data_dir) / FILE, json.dumps({"code": str(code).strip()}).encode("utf-8"))
    return status(data_dir, today)
