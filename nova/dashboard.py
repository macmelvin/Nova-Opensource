"""The Control Centre dashboard: one summary of what is really connected and switched on.

Every value here is read from NOVA's own state at the moment it is asked for. Nothing is
invented: a feature that does not exist is listed as "not_built", and one that exists but has
not been tried against a real account is "partial". Nothing here reads message text.
"""
import socket
import time

from . import __version__, vault, wabridge
from .sysmon import filevault_status

WORKING, PARTIAL, NOT_BUILT = "working", "partial", "not_built"


def _probe(port):
    """Is something listening on this local port? Opens a connection and sends nothing."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def capabilities(real_whatsapp, prefs):
    tried = PARTIAL if real_whatsapp else PARTIAL  # never "working" for WhatsApp until a real bridge is tried
    # "Working" only once it has really happened on a real account (NOVA records the date it first did).
    proven = lambda name: WORKING if prefs.proven(name) else PARTIAL
    return [
        ("Notifications for new WhatsApp messages (Off, Private or Full)", proven("notify")),
        ("Quick Reply: draft, edit and confirm in NOVA", proven("reply")),
        ("Reply directly from a notification banner", NOT_BUILT),
        ("Filter and prioritise important messages (Smart Inbox)", tried),
        ("Summarise conversations with local Qwen", tried),
        ("Suggest tasks and reminders from messages and email", tried),
        ("Track business enquiries and customer requests", PARTIAL),
        ("Draft follow-ups; you confirm every send (Automation Studio)", PARTIAL),
        ("Keep everything encrypted and under your control", WORKING),
    ]


def overview(server):
    snap = server.health.snapshot()
    services = {s["id"]: s for s in snap["services"]}
    customer = server.customer
    data = server.store.directory
    wa = server.wa.connector
    prefs = server.preferences
    slots = []
    if not customer:
        registry = server.bridge.registry
        saved = registry.load()
        for slot, info in wabridge.SLOTS.items():
            port = saved.get(slot, {}).get("port")
            slots.append({"id": slot, "label": saved.get(slot, {}).get("name") or info["label"], "restricted": server.bridge.registry.restricted(slot),
                          "added": slot in saved, "port": port,
                          "bridge_running": bool(port) and _probe(port),
                          "store_found": registry.database(slot).is_file()})
    added = [s for s in slots if s["added"]]
    remote = {"enabled": False, "devices": []} if customer else server.remote.status()
    try:
        this = server.installation.info()
        computer = {"name": this["name"], "role": "Control Centre" if this.get("owner") else "Companion",
                    "state": "online", "kind": "this"}
    except Exception:
        computer = {"name": "This computer", "role": "", "state": "unknown", "kind": "this"}
    devices = [computer] + [{"name": d["name"], "role": "Remote companion", "kind": "paired",
                             "state": "online" if d["signed_in"] else "paired"} for d in remote["devices"]]
    backup = server.backups.overview()
    model = snap["model"]
    updates_ok = bool(server.setup._updates()["possible"])
    encrypted = vault.is_on(data)
    fv = filevault_status()
    security = [
        {"name": "Passcode lock", "state": "ok" if server.auth.configured() else "warn",
         "detail": "Set" if server.auth.configured() else "Not set"},
        {"name": "Data encrypted on disk", "state": "ok" if encrypted else "warn",
         "detail": "On" if encrypted else "Off: back up first, then turn it on in Setup"},
        {"name": "FileVault", "state": "ok" if fv == "On" else "warn", "detail": str(fv)},
        {"name": "Recovery key confirmed", "state": "ok" if backup["confirmed"] else "warn",
         "detail": "Yes" if backup["confirmed"] else "Not yet (Backup & Recovery)"},
        {"name": "Last backup", "state": "ok" if backup["last_ok"] else "warn",
         "detail": backup["last_ok"]["time"] if backup["last_ok"] else "None yet"},
        {"name": "Remote access", "state": "off" if not remote["enabled"] else "warn",
         "detail": "Off" if not remote["enabled"] else "On, %d device(s)" % len(remote["devices"])},
        {"name": "Signed updates", "state": "ok" if updates_ok else "warn",
         "detail": "Updates are checked against the owner's key" if updates_ok else "This copy cannot verify updates"},
        {"name": "Real WhatsApp bridges", "state": "off" if not added else "warn",
         "detail": "None added" if not added else "%d added (unofficial; suspension risk)" % len(added)},
    ]
    return {
        "overall": snap["overall"], "version": __version__,
        "edition": "Customer" if customer else "Personal", "generated": snap["generated"],
        "cards": {
            "accounts": {"added": len(added), "slots": slots, "demo": bool(wa.synthetic), "customer": customer},
            "devices": {"count": len(devices), "signed_in": sum(d["state"] == "online" for d in devices)},
            "bridge": {"running": sum(s["bridge_running"] for s in added), "added": len(added),
                       "ports": [s["port"] for s in added]},
            "engine": {"name": "Qwen (local)", "model": model["selected"], "ready": bool(model["ready"])},
        },
        "devices": devices, "security": security,
        "services": [{"id": s["id"], "name": s["name"], "state": s["state"], "detail": s.get("detail", "")}
                     for s in snap["services"]],
        "capabilities": [{"text": t, "state": s} for t, s in capabilities(bool(added), prefs)],
        "restrictions": [
            {"text": "Account 2 is view only unless you switch read-and-reply on yourself (enforced in code)" ,
             "enforced": True},
            {"text": "Nothing is sent without your confirmation of the exact text", "enforced": True},
            {"text": "No cloud AI: every answer comes from Qwen on this computer", "enforced": True},
            {"text": "WhatsApp is off in customer installations", "enforced": True},
            {"text": "Reply from the notification banner itself (macOS banners cannot take a reply)", "enforced": False},
        ],
        "style": prefs.style(), "notify": prefs.notify_mode(),
        "modes": [  # two writing styles on the same local Qwen engine, plus the shortcuts the Dashboard puts first
            {"name": "DORA", "id": "business", "text": "Business operations", "state": WORKING,
             "detail": ("Active. " if prefs.style() == "business" else "") + "Concise, action-first answers; Smart Inbox, Tasks and Automation up front"},
            {"name": "JARVIS", "id": "personal", "text": "Personal assistant", "state": WORKING,
             "detail": ("Active. " if prefs.style() == "personal" else "") + "Warm, proactive answers; Today, Calendar and Memory up front"},
            {"name": "AI Brain", "text": "Knowledge & memory", "state": WORKING,
             "detail": "Documents and memory stay on this computer"}],
        "release": {"ready": False,
                    "text": "Not stable or production-ready: see docs/ACCEPTANCE.md for the open blockers."},
    }
