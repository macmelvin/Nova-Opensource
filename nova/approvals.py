"""One-time approvals: the owner approves one exact action, once, for a few minutes."""
import hashlib
import json
import secrets
import threading
import time

SECONDS = 300


def fingerprint(content):
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Approvals:
    def __init__(self):
        self.granted = {}  # token -> (subject, fingerprint, expiry)
        self.lock = threading.Lock()

    def grant(self, subject, content):
        """A token for exactly this content. Replaces any earlier one for the same subject."""
        with self.lock:
            self._revoke(subject)
            token = secrets.token_urlsafe(24)
            self.granted[token] = (subject, fingerprint(content), time.time() + SECONDS)
            return token

    def use(self, token, subject, content):
        """True once, and only if nothing differs from what was approved."""
        with self.lock:
            found = self.granted.pop(token, None) if isinstance(token, str) else None
        return bool(found and found[0] == subject and found[1] == fingerprint(content)
                    and time.time() <= found[2])

    def revoke(self, subject):
        with self.lock:
            self._revoke(subject)

    def _revoke(self, subject):
        self.granted = {t: g for t, g in self.granted.items() if g[0] != subject}
