"""Real WhatsApp through a lharries/whatsapp-mcp bridge. Personal edition only; off until you add an account.

NOVA never pairs by itself and never touches a bridge it did not set up for itself:
- each account's bridge lives in its own folder under NOVA's own data (`whatsapp-bridges/`),
  so an existing installation, such as BCOS's, can never be registered by mistake;
- port 8080 (the bridge's default, and so possibly someone else's) is refused;
- the bridge's database is opened read-only, and only for the chats you tick;
- Both accounts are read from the start. The owner can pause reading on Account 2 (passcode); pausing deletes
  what NOVA kept for it, and while paused NOVA does not read, store, summarise or send for it.
The bridge is an unofficial WhatsApp client. WhatsApp can suspend accounts that use one.
"""
import json
import re
import socket
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

from . import wamedia, warunner, whatsapp
from .auth import write_private

SLOTS = {"account_1": {"label": "Account 1", "pausable": False},
         "account_2": {"label": "Account 2", "pausable": True}}
RESERVED_PORTS = {8080}
RISK = ("WhatsApp does not allow unofficial apps. Linking this account through the bridge can get the "
        "number temporarily or permanently suspended, and a suspension also logs out every device on it. "
        "Use a number you can afford to lose, never one your business depends on.")
# The owner accepts this once, in WhatsApp > Setup, before any account can be added or connected.
ACCEPT_VERSION = 1
ACCEPT = ("Using NOVA with the unofficial WhatsApp bridge can get my WhatsApp account banned. "
          "I use it at my own risk.")
WHEN = re.compile(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)")


def _placeholder(label):
    """True for a stand-in name: 'Unknown contact (...)' or a bare phone number such as +6591234567."""
    return label.startswith("Unknown contact") or (label.startswith("+") and label[1:].isdigit())


class Registry:
    """Which slots are set up. Holds no message text, numbers or passwords."""

    def __init__(self, data_dir):
        self.path = Path(data_dir) / "whatsapp-bridges.json"
        self.root = Path(data_dir).parent / "whatsapp-bridges"

    def load(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))["accounts"]
            return {k: v for k, v in saved.items() if k in SLOTS}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def restricted(self, slot):
        """An account is read unless the owner paused it (only Account 2 can be paused)."""
        return SLOTS[slot]["pausable"] and self.load().get(slot, {}).get("paused") is True

    def save(self, accounts):
        write_private(self.path, json.dumps({"accounts": accounts}, indent=2).encode())

    def accepted(self):
        try:
            return json.loads((self.path.parent / "whatsapp-risk.json").read_text(encoding="utf-8")).get("version") == ACCEPT_VERSION
        except (OSError, ValueError, AttributeError):
            return False

    def accept(self):
        write_private(self.path.parent / "whatsapp-risk.json", json.dumps({"version": ACCEPT_VERSION}).encode())

    def folder(self, slot):
        return self.root / slot

    def database(self, slot):
        return self.folder(slot) / "store" / "messages.db"


def _marks(values):
    return ",".join("?" * len(values))


class BridgeConnector(whatsapp.Connector):
    synthetic = False

    def __init__(self, registry, urlopen=urllib.request.urlopen, token=None):
        self.registry, self.urlopen, self.token = registry, urlopen, token or (lambda slot: None)

    def _request(self, account, path, body):
        headers = {"Content-Type": "application/json"}
        if self.token(account):  # only NOVA may call the bridge it started
            headers["X-Nova-Token"] = self.token(account)
        return urllib.request.Request("http://127.0.0.1:%d/api/%s" % (self._slots()[account]["port"], path),
                                      json.dumps(body).encode(), headers)

    def _slots(self):
        return self.registry.load()

    def accounts(self):
        return [{"id": slot, "label": info.get("name") or info.get("label") or SLOTS[slot]["label"], "number": "bridge found" if self.registry.database(slot).is_file() else "bridge not started",
                 "restricted": self.registry.restricted(slot)} for slot, info in self._slots().items()]

    def _open(self, account):
        if account not in self._slots() or self.registry.restricted(account):
            raise whatsapp.WhatsAppError("NOVA does not read this account.", 403)
        path = self.registry.database(account)
        if not path.is_file():
            raise whatsapp.WhatsAppError("The bridge has not created its message store yet. Start it and "
                                         "scan its QR code.", 409)
        return sqlite3.connect("file:%s?mode=ro" % quote(str(path)), uri=True, timeout=5)

    def chats(self, account):
        if account not in self._slots() or self.registry.restricted(account):
            return []  # Account 2: nothing is opened, read or listed
        try:
            db = self._open(account)
        except whatsapp.WhatsAppError:
            return []
        with db:
            shown = "(COALESCE(m.content, '') != '' OR COALESCE(m.media_type, '') != '')" if self._has_media(db) \
                else "(m.content IS NOT NULL AND m.content != '')"
            # The bridge does not store WhatsApp's read marks. "Unread" here means: messages they sent
            # in the last 7 days after the last one you sent, so chats you've already answered stay quiet.
            # A chat's saved date can lag far behind its messages (groups especially), so the real latest
            # message decides the order. Every group is listed, however quiet.
            rows = db.execute(
                "WITH listed AS (SELECT c.jid, c.name, COALESCE(r.t, c.last_message_time) AS latest FROM chats c "
                "LEFT JOIN (SELECT chat_jid, MAX(timestamp) AS t FROM messages GROUP BY chat_jid) r "
                "ON r.chat_jid = c.jid WHERE c.jid != 'status@broadcast'), "  # Status updates are not a conversation
                "picked AS (SELECT jid FROM listed ORDER BY latest DESC LIMIT 300) "
                "SELECT c.jid, COALESCE(c.name, c.jid), (SELECT COUNT(*) FROM messages m WHERE m.chat_jid = c.jid "
                "AND m.is_from_me = 0 AND " + shown + " "
                "AND m.timestamp >= strftime('%Y-%m-%d', 'now', '-7 day') "
                "AND m.timestamp > COALESCE((SELECT MAX(x.timestamp) FROM messages x WHERE x.chat_jid = c.jid "
                "AND x.is_from_me = 1), '')), "
                # Not replied: in the last 30 days, the latest message is theirs.
                "COALESCE((SELECT m.is_from_me = 0 FROM messages m WHERE m.chat_jid = c.jid AND " + shown + " "
                "AND m.timestamp >= strftime('%Y-%m-%d', 'now', '-30 day') "
                "ORDER BY m.timestamp DESC LIMIT 1), 0) FROM listed c "
                "WHERE c.jid IN (SELECT jid FROM picked) OR c.jid LIKE '%@g.us' "
                "ORDER BY c.latest DESC").fetchall()
        names = self._contacts(account)
        twins = self._twins(account, names)
        found, borrowed = {}, None
        for jid, name, n, theirs in rows:  # newest first, so a merged person keeps their newest place
            chat = twins.get(jid, jid)
            label = self._label(jid, name, names)
            if label.startswith("+") and label[1:].isdigit():  # only a number: perhaps your other account knows who it is
                if borrowed is None:
                    borrowed = self._borrowed(account)
                label = borrowed.get(label[1:], label)
            if chat not in found:
                found[chat] = {"id": chat, "name": label, "group": chat.endswith("@g.us"), "unread": min(n, 99),
                               "waiting": bool(theirs) and not chat.endswith("@g.us")}  # a group is rarely waiting
            elif _placeholder(found[chat]["name"]) and not _placeholder(label):
                found[chat]["name"] = label  # a merged person keeps a real name if either half has one
        for chat in set(twins.values()) & set(found):  # judged over both halves: a reply in one answers the other
            found[chat]["unread"], found[chat]["waiting"] = self._merged_state(account, self._ids(account, chat, names))
        return list(found.values())

    def _twins(self, account, known):
        """WhatsApp can save one person twice, under the number and under a private ID. Returns
        {either id: the number id} for people who have both."""
        db = self._open(account)
        with db:
            saved = {r[0] for r in db.execute("SELECT jid FROM chats")}
        found = {}
        for lid, number in known["numbers"].items():
            private, plain = "%s@lid" % lid, "%s@s.whatsapp.net" % number
            if private in saved and plain in saved:
                found[private] = found[plain] = plain
        return found

    def _ids(self, account, chat, known=None):
        """Every id this person's messages may be saved under."""
        numbers = (known or self._contacts(account))["numbers"]
        user = chat.split("@")[0]
        if chat.endswith("@s.whatsapp.net"):
            return [chat] + sorted("%s@lid" % lid for lid, number in numbers.items() if number == user)
        if chat.endswith("@lid") and user in numbers:
            return ["%s@s.whatsapp.net" % numbers[user], chat]
        return [chat]

    def _merged_state(self, account, ids):
        db = self._open(account)
        with db:
            media = "OR COALESCE(media_type, '') != ''" if self._has_media(db) else ""
            rows = db.execute("SELECT is_from_me, timestamp >= strftime('%Y-%m-%d', 'now', '-7 day'), "
                              "timestamp >= strftime('%Y-%m-%d', 'now', '-30 day') FROM messages "
                              "WHERE chat_jid IN (" + _marks(ids) + ") AND (COALESCE(content, '') != '' " + media +
                              ") ORDER BY timestamp DESC LIMIT 200", ids).fetchall()
        unread = 0
        for mine, week, _ in rows:
            if mine or not week:
                break
            unread += 1
        return min(unread, 99), bool(rows) and not rows[0][0] and bool(rows[0][2])

    @staticmethod
    def _has_media(db):
        """Older bridge stores have no media columns: then only text exists."""
        try:
            return {"media_type", "filename", "file_length"} <= {r[1] for r in db.execute("PRAGMA table_info(messages)")}
        except sqlite3.Error:
            return False

    def _borrowed(self, account):
        """Names your OTHER accounts know, by phone number: a person saved on one phone but not on the other.
        Only accounts NOVA may read are used (a view-only account is never opened), and only to label a chat."""
        found = {}
        for other in self._slots():
            if other == account or self.registry.restricted(other) or not self.registry.database(other).is_file():
                continue
            known = self._contacts(other)
            for jid, name in known["names"].items():
                found.setdefault(jid.split("@")[0], name)
            try:
                db = self._open(other)
                with db:
                    rows = db.execute("SELECT jid, name FROM chats WHERE jid NOT LIKE '%@g.us' AND jid != 'status@broadcast'").fetchall()
                db.close()
            except (whatsapp.WhatsAppError, sqlite3.Error):
                continue
            for jid, name in rows:
                user = jid.split("@")[0]
                number = known["numbers"].get(user, user if jid.endswith("@s.whatsapp.net") else None)
                if number and name and name.strip() not in (jid, user) and not name.strip().isdigit():
                    found.setdefault(number, name.strip())
        return found

    def act(self, account, action, body):
        """Ask the bridge to delete a message for everyone, or react. Only for accounts NOVA may use."""
        if account not in self._slots() or self.registry.restricted(account):
            raise whatsapp.WhatsAppError("NOVA never acts on this account.", 403)
        path = {"revoke": "revoke", "react": "react"}.get(action)
        if action == "react" and not body.get("sender") and body.get("mine") is False:
            body = dict(body, sender=body["recipient"])  # their message: the sender is the chat's number
        if not path:
            raise whatsapp.WhatsAppError("Not supported.", 400)
        request = self._request(account, path, body)
        try:
            with self.urlopen(request, timeout=30) as reply:
                answer = json.loads(reply.read() or b"{}")
        except urllib.error.URLError as err:
            if isinstance(err.reason, (ConnectionRefusedError, socket.gaierror)):
                raise whatsapp.WhatsAppError("The bridge is not running.", 503)
            raise whatsapp.WhatsAppError("WhatsApp did not answer. Check your phone.", 502)
        if answer.get("success") is not True:
            raise whatsapp.WhatsAppError("WhatsApp refused it. Check your phone.", 502)
        return answer

    def contact_names(self, account):
        """Saved names of this account's contacts. Nothing for a paused account."""
        if account not in self._slots() or self.registry.restricted(account):
            return {}
        return dict(self._contacts(account)["names"])

    def _contacts(self, account):
        """Names the bridge's own session store knows (read-only). Empty when it has none."""
        path = self.registry.folder(account) / "store" / "whatsapp.db"
        found = {"names": {}, "numbers": {}}
        if not path.is_file():
            return found
        try:
            db = sqlite3.connect("file:%s?mode=ro" % quote(str(path)), uri=True, timeout=5)
            with db:
                for jid, first, full, push, business in db.execute(
                        "SELECT their_jid, first_name, full_name, push_name, business_name FROM whatsmeow_contacts"):
                    name = next((v for v in (full, first, business, push) if v and v.strip()), None)
                    if name:
                        found["names"][str(jid)] = name.strip()
                try:
                    for lid, number in db.execute("SELECT lid, pn FROM whatsmeow_lid_map"):
                        found["numbers"][str(lid).split("@")[0]] = str(number).split("@")[0]
                except sqlite3.Error:
                    pass  # an older bridge has no ID map
            db.close()
        except sqlite3.Error:
            return {"names": {}, "numbers": {}}
        return found

    @staticmethod
    def _label(jid, name, known):
        """A readable chat name: the saved one, else a contact name, else the phone number, else 'Unknown contact'."""
        user = jid.split("@")[0]
        if jid.endswith("@g.us") or (name and name != jid and name.strip() != user and not name.strip().isdigit()):
            return name
        number = known["numbers"].get(user, user if jid.endswith("@s.whatsapp.net") else None)
        for key in (jid, "%s@s.whatsapp.net" % number if number else None):
            if key and key in known["names"]:
                return known["names"][key]
        if number and number.isdigit():
            return "+%s" % number  # not in your contacts, but WhatsApp told us the number: better than "Unknown"
        return "Unknown contact (…%s)" % user[-4:]

    @staticmethod
    def _has_reactions(db):
        """A store written by an older bridge has no reactions table."""
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reactions'").fetchone())

    def _member(self, user, known, borrowed):
        """A group member's name: your contacts, else what your other account calls them, else their number."""
        private = user in known["numbers"] or "%s@lid" % user in known["names"] or len(user) > 13
        label = self._label("%s@%s" % (user, "lid" if private else "s.whatsapp.net"), user, known)
        if label.startswith("Unknown contact"):
            return "Group member (…%s)" % user[-4:]
        return borrowed.get(label[1:], label) if label.startswith("+") else label

    def delete_chat(self, account, chat):
        """Delete this conversation's rows from the bridge's saved copy on this computer (not from WhatsApp)."""
        self._open(account).close()  # refuses Account 2 while it is paused, and a missing store
        ids = self._ids(account, chat)
        db = sqlite3.connect(str(self.registry.database(account)), timeout=10)
        try:
            with db:
                marks = _marks(ids)
                count = db.execute("SELECT COUNT(*) FROM messages WHERE chat_jid IN (%s)" % marks, ids).fetchone()[0]
                db.execute("DELETE FROM messages WHERE chat_jid IN (%s)" % marks, ids)
                db.execute("DELETE FROM chats WHERE jid IN (%s)" % marks, ids)
                if self._has_reactions(db):
                    db.execute("DELETE FROM reactions WHERE chat_jid IN (%s)" % marks, ids)
        except sqlite3.Error:
            raise whatsapp.WhatsAppError("Could not delete: the bridge store is busy or read-only.", 503)
        finally:
            db.close()
        return count

    def latest(self, account, chat):
        db = self._open(account)
        with db:
            ids = self._ids(account, chat)
            row = db.execute("SELECT MAX(timestamp) FROM messages WHERE chat_jid IN (%s)" % _marks(ids), ids).fetchone()
        return row[0] if row and row[0] else None

    def unread_since(self, account, chat, marker):
        ids = self._ids(account, chat)
        db = self._open(account)
        with db:
            shown = "(COALESCE(m.content, '') != '' OR COALESCE(m.media_type, '') != '')" if self._has_media(db) \
                else "(m.content IS NOT NULL AND m.content != '')"
            row = db.execute(
                "SELECT COUNT(*) FROM messages m WHERE m.chat_jid IN (" + _marks(ids) + ") AND m.is_from_me = 0 "
                "AND " + shown + " AND m.timestamp > ? "
                "AND m.timestamp > COALESCE((SELECT MAX(x.timestamp) FROM messages x WHERE x.chat_jid IN ("
                + _marks(ids) + ") AND x.is_from_me = 1), '')", ids + [marker] + ids).fetchone()
        return min(row[0], 99)

    def find(self, account, chat, wanted):
        """The latest messages of one chat containing the words, however old."""
        return self.messages(account, chat, wanted)

    def messages(self, account, chat, wanted=None):
        ids = self._ids(account, chat)
        where, values = "", list(ids)
        if wanted:
            like = "%" + re.sub(r"([%_\\])", r"\\\1", wanted) + "%"
            where = "AND (content LIKE ? ESCAPE '\\' OR sender LIKE ? ESCAPE '\\') "
            values += [like, like]
        db = self._open(account)
        with db:
            if self._has_media(db):
                rows = db.execute("SELECT id, sender, content, timestamp, is_from_me, COALESCE(media_type, ''), "
                                  "COALESCE(filename, ''), COALESCE(file_length, 0) FROM messages "
                                  "WHERE chat_jid IN (" + _marks(ids) + ") AND (COALESCE(content, '') != '' OR COALESCE(media_type, '') != '') "
                                  + where + "ORDER BY timestamp DESC LIMIT 100", values).fetchall()
            else:
                rows = [r + ("", "", 0) for r in db.execute(
                    "SELECT id, sender, content, timestamp, is_from_me FROM messages "
                    "WHERE chat_jid IN (" + _marks(ids) + ") AND content IS NOT NULL AND content != '' "
                    + where + "ORDER BY timestamp DESC LIMIT 100", values).fetchall()]
            reactions = {}
            if self._has_reactions(db):
                for ident, emoji in db.execute("SELECT message_id, emoji FROM reactions WHERE chat_jid IN ("
                                               + _marks(ids) + ")", ids):
                    reactions.setdefault(str(ident), []).append(str(emoji)[:8])
        found = []
        seen = set()
        group = chat.endswith("@g.us")
        known = self._contacts(account) if group else None
        borrowed, people = None, {}
        for ident, sender, content, stamp, mine, media, filename, size in reversed(rows):
            if ident in seen:  # saved under both ids
                continue
            seen.add(ident)
            when = WHEN.search(str(stamp))
            who = str(sender).split("@")[0]
            if group and not mine and who.isdigit():  # in a group, say who it is rather than WhatsApp's private ID
                if who not in people:
                    if borrowed is None:
                        borrowed = self._borrowed(account)
                    people[who] = self._member(who, known, borrowed)
                who = people[who]
            message = {"id": str(ident), "sender": "Me" if mine else who,
                       "mine": bool(mine), "time": "%s %s" % when.groups() if when else str(stamp)[:16],
                       "text": content or ""}
            if media:  # only what it is; the file itself is fetched when you press Show
                message["media"] = {"type": media if media in wamedia.KINDS else "document",
                                    "name": re.sub(r"[^\w .()+-]", "", Path(filename).name)[:60] or media,
                                    "size": int(size) if isinstance(size, int) else 0}
            if str(ident) in reactions:
                message["reactions"] = reactions[str(ident)]
            found.append(message)
        return found

    def media(self, account, chat, message_id):
        """Fetch one picture, video or voice note through the bridge, only when asked. Nothing else is opened."""
        if not re.fullmatch(r"[\w.-]{1,120}", str(message_id)):
            raise whatsapp.WhatsAppError("That message could not be found.", 404)
        db = self._open(account)  # refuses Account 2 while it is paused
        with db:
            ids = self._ids(account, chat)
            row = db.execute("SELECT COALESCE(media_type, ''), COALESCE(file_length, 0), COALESCE(filename, ''), "
                             "chat_jid FROM messages WHERE id = ? AND chat_jid IN (%s)" % _marks(ids),
                             [message_id] + ids).fetchone() if self._has_media(db) else None
        if not row or row[0] not in wamedia.KINDS:
            raise whatsapp.WhatsAppError("That message has no picture, video or voice note.", 404)
        if isinstance(row[1], int) and row[1] > wamedia.MAX_MEDIA * 2:
            raise whatsapp.WhatsAppError("That file is too large to show here.", 413)
        base, chat = self.registry.folder(account) / "store", row[3]  # the id this file is saved under
        saved = base / chat.replace(":", "_") / Path(row[2]).name
        if not wamedia.inside(base, saved):
            request = self._request(account, "download", {"message_id": message_id, "chat_jid": chat})
            try:
                with self.urlopen(request, timeout=120) as reply:
                    answer = json.loads(reply.read(100_000) or b"{}")
            except (urllib.error.URLError, OSError, ValueError):
                raise whatsapp.WhatsAppError("The bridge could not fetch it. Is it running?", 502)
            if answer.get("success") is not True or not isinstance(answer.get("path"), str):
                raise whatsapp.WhatsAppError("WhatsApp would not give that file now.", 502)
            saved = Path(answer["path"])
        return {"path": saved, "base": base}

    def send(self, account, chat, text, key, media=None):
        slot = self._slots().get(account)
        if not slot or self.registry.restricted(account):
            raise whatsapp.NotSent("NOVA never sends from this account.")
        outgoing = {"recipient": chat, "message": text}
        if media:
            outgoing["media_path"] = str(media["path"])
        request = self._request(account, "send", outgoing)
        try:
            with self.urlopen(request, timeout=180 if media else 20) as reply:
                answer = json.loads(reply.read() or b"{}")
        except urllib.error.URLError as err:
            if isinstance(err.reason, (ConnectionRefusedError, socket.gaierror)):
                raise whatsapp.NotSent("The bridge is not running.")
            raise  # the request may have gone: the caller records the outcome as unknown
        if answer.get("success") is not True:
            raise whatsapp.NotSent("The bridge refused it.")


class Bridge:
    """Setup from NOVA's window. Everything here is local, personal-edition only, and asks again for the passcode."""

    def __init__(self, server, notify=None):
        self.server = server
        self.registry = Registry(server.store.directory)
        self.runner = warunner.Runner(self.registry, notify=notify)

    def apply(self):
        """Use the real connector once an account is set up; otherwise the made-up demo."""
        if self.server.customer:
            return
        self.server.wa.connector = BridgeConnector(self.registry, token=self.runner.token) if self.registry.load() \
            else whatsapp.SyntheticConnector()

    def status(self):
        saved = self.registry.load()
        return {"risk": RISK, "accept": ACCEPT, "risk_accepted": self.registry.accepted(),
                "program": self.runner.available(), "slots": [
            {"id": slot, "label": info["label"], "restricted": self.registry.restricted(slot),
             "pausable": info["pausable"], "name": saved.get(slot, {}).get("name") or "", "access": not self.registry.restricted(slot),
             "added": slot in saved,
             "port": saved.get(slot, {}).get("port"), "folder": str(self.registry.folder(slot)),
             "link": self.runner.state(slot) if slot in saved else None,
             "store_found": self.registry.database(slot).is_file(), "phrase": "PAIR " + info["label"].upper()}
            for slot, info in SLOTS.items()]}

    def add(self, body):
        slot = body.get("slot")
        if slot not in SLOTS:
            raise whatsapp.WhatsAppError("Unknown account.", 400)
        self._need_acceptance()
        if body.get("risk_ack") is not True:
            raise whatsapp.WhatsAppError("Tick the box to accept the suspension risk.", 400)
        self.server.accounts._confirm(body.get("passcode"))
        if str(body.get("confirm") or "").strip() != "PAIR " + SLOTS[slot]["label"].upper():
            raise whatsapp.WhatsAppError("Type the confirmation words exactly to add this account.", 400)
        port = body.get("port")
        saved = self.registry.load()
        if port in (None, 0):  # NOVA picks one; it checks again that it is free when it connects
            port = next(p for p in range(warunner.FIRST_PORT, warunner.FIRST_PORT + 200)
                        if all(v["port"] != p for k, v in saved.items() if k != slot) and warunner.port_free(p))
        if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535 \
                or port in RESERVED_PORTS or any(v["port"] == port for k, v in saved.items() if k != slot):
            raise whatsapp.WhatsAppError("Use a free port between 1024 and 65535, not 8080 (another bridge "
                                         "may be using it).", 400)
        self.registry.folder(slot).mkdir(parents=True, exist_ok=True)
        saved[slot] = {"label": SLOTS[slot]["label"], "port": port}
        self.registry.save(saved)
        self.apply()
        return self.status()

    def access(self, body):
        """Pause or resume reading for an account that can be paused (Account 2)."""
        slot = body.get("slot")
        saved = self.registry.load()
        if slot not in SLOTS or not SLOTS[slot]["pausable"] or slot not in saved:
            raise whatsapp.WhatsAppError("Add this account first.", 400)
        self.server.accounts._confirm(body.get("passcode"))
        if body.get("allow") is True:
            saved[slot].pop("paused", None)
        else:
            saved[slot]["paused"] = True
            try:  # what NOVA kept for it (ticked chats, drafts) is deleted when reading is paused
                (self.server.wa.directory / (slot + ".vault")).unlink()
            except OSError:
                pass
        self.registry.save(saved)
        self.apply()
        return self.status()

    def rename(self, body):
        """A name you choose for an account, such as its number. Empty puts the default name back."""
        slot = body.get("slot")
        saved = self.registry.load()
        if slot not in saved:
            raise whatsapp.WhatsAppError("Add this account first.", 400)
        name = str(body.get("name") or "").strip()
        if name and not re.fullmatch(r"[\w +().-]{1,40}", name):
            raise whatsapp.WhatsAppError("Use up to 40 letters, digits, spaces or + ( ) . -", 400)
        if name:
            saved[slot]["name"] = name
        else:
            saved[slot].pop("name", None)
        self.registry.save(saved)
        self.apply()
        return self.status()

    def connect(self, body):
        """Start the bridge for an account you already added; it shows a QR code if not linked yet."""
        slot = body.get("slot")
        number = re.sub(r"[ +()-]", "", str(body.get("number") or ""))
        if number and not re.fullmatch(r"\d{8,15}", number):
            raise whatsapp.WhatsAppError("Type the full phone number with country code, digits only.", 400)
        self._need_acceptance()
        if slot not in self.registry.load():
            raise whatsapp.WhatsAppError("Add this account first.", 400)
        problem = self.runner.start(slot, number=number, replace=body.get("replace") is True)
        if problem == "older":
            raise whatsapp.WhatsAppError("A bridge you started earlier is still running for this account. "
                                         "Press Take over to stop it and let NOVA run it.", 409)
        if problem:
            raise whatsapp.WhatsAppError(problem, 409)
        self.apply()
        return self.status()

    def _need_acceptance(self):
        if not self.registry.accepted():
            raise whatsapp.WhatsAppError("Tick the WhatsApp risk box in WhatsApp > Setup first.", 409)

    def accept_risk(self, body):
        """Once, for all accounts: the owner accepts that the unofficial bridge can get the number banned."""
        self.server.accounts._confirm(body.get("passcode"))
        if body.get("risk_ack") is not True:
            raise whatsapp.WhatsAppError("Tick the box to accept the risk.", 400)
        self.registry.accept()
        return self.status()

    def disconnect(self, body):
        if body.get("slot") not in SLOTS:
            raise whatsapp.WhatsAppError("Unknown account.", 400)
        self.runner.stop(body["slot"])
        return self.status()

    def qr(self, slot):
        path = self.runner.qr_file(slot) if slot in SLOTS else None
        try:
            return path.read_bytes() if path else None
        except OSError:
            return None

    def remove(self, body):
        if body.get("slot") in SLOTS:
            self.runner.stop(body["slot"])
        saved = self.registry.load()
        saved.pop(body.get("slot"), None)
        self.registry.save(saved)
        self.apply()
        return self.status()


def handle(bridge, operation, body, local):
    if operation == "bridgestatus":
        return bridge.status()
    if not local:
        raise whatsapp.WhatsAppError("Accounts can only be changed from the computer NOVA runs on.", 403)
    if operation == "bridgeriskaccept":
        return bridge.accept_risk(body)
    if operation == "bridgeconnect":
        return bridge.connect(body)
    if operation == "bridgedisconnect":
        return bridge.disconnect(body)
    if operation == "bridgeadd":
        return bridge.add(body)
    if operation == "bridgerename":
        return bridge.rename(body)
    if operation == "bridgeaccess":
        return bridge.access(body)
    if operation == "bridgeremove":
        return bridge.remove(body)
    raise whatsapp.WhatsAppError("Not found.", 404)
