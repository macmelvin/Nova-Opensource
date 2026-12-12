"""Assistant style (Business or Personal) and WhatsApp notification mode (Off, Private, Full).

Both are small switches kept in one plain file in NOVA's data folder: neither holds anything secret.
The style only changes how Qwen writes and which shortcuts the Dashboard puts first. It is not a
separate engine. The notifier only looks at conversations you ticked, never at Account 2, and
never sends anything: a notification is shown on this Mac and nothing more.
"""
import json
import sys
import threading
import time
from pathlib import Path

from .auth import write_private

STYLES = {
    "business": ("Business (DORA-style)",
                 " Work style: lead with the decision, deadline or next action. Be concise and structured; "
                 "use short bullets when there are several items; name owners and dates when you know them; "
                 "keep a professional tone."),
    "personal": ("Personal (JARVIS-style)",
                 " Personal style: be warm and proactive. Offer one helpful next step, such as a reminder or "
                 "a calendar check you can suggest, and keep the tone friendly and conversational."),
}
NOTIFY = {"off": "No notifications", "private": "Name of the chat only, no message text",
          "full": "Chat name and the start of the message"}


class Preferences:
    def __init__(self, directory):
        self.path = Path(directory) / "assistant-preferences.json"
        self.lock = threading.Lock()

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data):
        write_private(self.path, json.dumps(data, indent=2).encode())

    def style(self):
        value = self._read().get("style")
        return value if value in STYLES else None

    def set_style(self, value):
        if value not in STYLES and value != "":
            raise ValueError("Choose business or personal.")
        with self.lock:
            data = self._read()
            data["style"] = value
            self._write(data)

    def style_note(self):
        return STYLES[self.style()][1] if self.style() else ""

    def notify_mode(self):
        value = self._read().get("notify")
        return value if value in NOTIFY else "off"

    def set_notify(self, value):
        if value not in NOTIFY:
            raise ValueError("Choose off, private or full.")
        with self.lock:
            data = self._read()
            data["notify"] = value
            if value == "off":
                data.pop("seen", None)  # start fresh next time: no flood of old messages
            self._write(data)

    def prove(self, name):
        """Remember that a feature really worked on a real account (a date, nothing else)."""
        with self.lock:
            data = self._read()
            proof = data.setdefault("proof", {})
            if name not in proof:
                proof[name] = time.strftime("%Y-%m-%d")
                self._write(data)

    def proven(self, name):
        proof = self._read().get("proof")
        return isinstance(proof, dict) and name in proof

    def seen(self):
        data = self._read().get("seen")
        return data if isinstance(data, dict) else {}

    def remember(self, seen):
        with self.lock:
            data = self._read()
            data["seen"] = seen
            self._write(data)


class Notifier:
    """Shows a macOS notification when a ticked WhatsApp chat gets a new message from someone else."""

    def __init__(self, server, notify):
        self.server, self.notify = server, notify

    def poll(self, key):
        prefs, wa = self.server.preferences, self.server.wa
        mode = prefs.notify_mode()
        if mode == "off" or self.server.customer or wa.connector.synthetic or key is None:
            return 0
        seen, shown = dict(prefs.seen()), 0
        for account in wa.connector.accounts():
            if account.get("restricted"):
                continue  # Account 2 is never read
            try:
                names = {c["id"]: c["name"] for c in wa.connector.chats(account["id"])}
                chats = list(wa._load(key, account["id"])["selected"])
            except Exception:
                continue
            for chat in chats:
                try:
                    messages = wa.connector.messages(account["id"], chat)
                except Exception:
                    continue
                if not messages:
                    continue
                marker = "%s|%s" % (account["id"], chat)
                last = seen.get(marker)
                ids = [m["id"] for m in messages]
                seen[marker] = ids[-1]
                if last is None or last not in ids:
                    continue  # first look: remember where we are, never announce old messages
                fresh = [m for m in messages[ids.index(last) + 1:] if not m["mine"]]
                if not fresh:
                    continue
                name = names.get(chat, "a chat")
                text = fresh[-1]["text"].replace("\n", " ")[:80] if mode == "full" else ""
                count = "%d new messages" % len(fresh) if len(fresh) > 1 else "New message"
                self.notify("WhatsApp · " + name, text or count, count if text else "Open NOVA to read it")
                prefs.prove("notify")
                shown += 1
        prefs.remember(seen)
        return shown

    def start(self, interval=30):
        def loop():
            while True:
                try:
                    if self.server.installation.may_schedule():
                        self.poll(self.server.studio.key)
                except Exception as err:
                    print("WhatsApp notifier: %s" % type(err).__name__, file=sys.stderr)
                time.sleep(interval)
        threading.Thread(target=loop, daemon=True).start()


def handle(server, operation, body):
    prefs = server.preferences
    try:
        if operation == "notifyset":
            prefs.set_notify(body.get("mode"))
        elif operation == "styleset":
            prefs.set_style(body.get("style", ""))
    except ValueError as err:
        from .whatsapp import WhatsAppError
        raise WhatsAppError(str(err), 400)
    return {"notify": prefs.notify_mode(), "notify_modes": NOTIFY, "style": prefs.style(),
            "styles": {k: v[0] for k, v in STYLES.items()}}
