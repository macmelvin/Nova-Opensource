"""A support contact for the floating WhatsApp button.

The number is not in the code, which is public. A build adds support_contact.json
(tools/build_mac.py --support-whatsapp), and NOVA reads it from NOVA_SUPPORT_CONTACT.
With no file, NOVA shows no button.
"""
import json
import os
import re
from pathlib import Path

NUMBER = re.compile(r"[0-9]{8,15}")  # country code first, digits only, no plus sign


def valid(number):
    return bool(NUMBER.fullmatch(str(number or "")))


def whatsapp():
    path = os.environ.get("NOVA_SUPPORT_CONTACT")
    if not path:
        return ""
    try:
        number = str(json.loads(Path(path).read_text(encoding="utf-8")).get("whatsapp", ""))
    except (OSError, ValueError, AttributeError):
        return ""
    return number if valid(number) else ""
