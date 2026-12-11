"""The HTTPS door for paired devices. Same NOVA behind it, with far fewer things allowed."""
import re
import socket
import ssl
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

from .remote import DEVICE_SECONDS, RemoteError
from .server import Handler

# Anything not listed here can only be done on the NOVA computer itself: adding folders,
# MCP tools, automations, sending, calendar changes, web search, WhatsApp, device settings.
ID = r"[0-9a-f]{32}"
ALLOWED = {
    "GET": [r"/api/(version|auth|status|settings|health|tasks|briefing|memory|conversations|voice|web)",
            r"/api/conversations/%s" % ID],
    "POST": [r"/api/auth/(login|logout)", r"/api/chat", r"/api/web/prepare", r"/api/conversations",
             r"/api/tasks(/parse|/%s/snooze)?" % ID, r"/api/memory(/command)?",
             r"/api/briefing/summary", r"/api/cal/(agenda|search)",
             r"/api/mail/(overview|read|search|summary)", r"/api/inbox/(list|mark|summary)",
             r"/api/auto/(overview|view)", r"/api/notes/(list|read)",
             r"/api/brain/(workspaces|status|search)", r"/api/health/report"],
    "PATCH": [r"/api/tasks/%s" % ID, r"/api/memory/%s" % ID, r"/api/conversations/%s" % ID],
    "DELETE": [r"/api/tasks/%s" % ID, r"/api/memory/%s" % ID, r"/api/conversations/%s" % ID],
}
NO_SIGN_IN = ("/api/version", "/api/auth", "/api/auth/login")


def allowed(method, path):
    return any(re.fullmatch(pattern, path) for pattern in ALLOWED.get(method, ()))


class RemoteHandler(Handler):
    timeout = 60

    def _local_request(self):
        """The Host and Origin must be exactly this door's, so other web pages can't use it."""
        address = "%s:%d" % self.server.server_address[:2]
        origin = self.headers.get("Origin")
        return self.headers.get("Host") == address and origin in (None, "https://" + address)

    def _paired(self):
        name = "nova_device_%d=" % self.server.server_address[1]
        for part in self.headers.get("Cookie", "").split(";"):
            if part.strip().startswith(name):
                return self.server.remote.device_for(part.strip()[len(name):])
        return None

    def _cookie(self, value, extra=""):
        if value:
            self.server.remote.bind(value, self.paired)
        return super()._cookie(value, extra) + "; Secure"

    def end_headers(self):
        self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def _refuse(self, code, message):
        self.close_connection = True
        self._error(code, message)

    def _asset(self, path):
        from .server import FILES
        data = self.server.assets[path]
        self._headers(200, FILES[path][1], len(data))
        self.wfile.write(data)

    def _gate(self):
        """True if this request may go on to NOVA."""
        self.set_cookie = None
        remote = self.server.remote
        if not self._local_request():
            return self._refuse(403, "Not allowed.")
        if not remote.active():
            return self._refuse(403, "Remote access is off.")
        path = self.path.split("?")[0]
        if path != urlsplit(self.path).path:
            return self._refuse(400, "Not allowed.")
        self.paired = self._paired()
        if not self.paired:
            if self.command == "GET" and path == "/":
                return self._asset("/pair.html")
            if self.command == "GET" and path in ("/pair.js", "/style.css"):
                return self._asset(path)
            if self.command == "POST" and path == "/api/remote/pair":
                return self._pair()
            return self._refuse(401, "This device is not paired. Reload the page.")
        if not path.startswith("/api/"):
            return True
        if not allowed(self.command, path):
            return self._refuse(403, "This can only be done on the NOVA computer itself.")
        token = self._token()
        if path == "/api/auth":
            unlocked = bool(remote.session_ok(token, self.paired, False)
                            and self.server.auth.key(token, False))
            return self._json(200, {"configured": True, "unlocked": unlocked, "remote": True})
        if path not in NO_SIGN_IN and not remote.session_ok(token, self.paired, self._is_active(path)):
            return self._refuse(401, "NOVA is locked. Enter your passcode.")
        return True

    def _pair(self):
        body = self._body()
        if body is None:
            return None
        try:
            secret = self.server.remote.pair(body.get("code"), body.get("name"))
        except RemoteError as err:
            return self._refuse(err.code, str(err))
        self.set_cookie = "nova_device_%d=%s; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=%d" % (
            self.server.server_address[1], secret, DEVICE_SECONDS)
        self._json(200, {"ok": True})

    def do_GET(self):
        if self._gate() is True:
            super().do_GET()

    def do_POST(self):
        if self._gate() is True:
            super().do_POST()

    def do_PATCH(self):
        if self._gate() is True:
            super().do_PATCH()

    def do_DELETE(self):
        if self._gate() is True:
            super().do_DELETE()


class Gateway(ThreadingHTTPServer):
    """Shares everything with the local server, and speaks only HTTPS."""
    daemon_threads = True

    def __init__(self, main):
        self.main = main
        settings = main.remote.settings()
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.options |= ssl.OP_NO_TLSv1 | ssl.OP_NO_TLSv1_1
        self.context.load_cert_chain(str(main.remote.cert), str(main.remote.key))
        super().__init__((settings["address"], settings["port"]), RemoteHandler)
        main.remote.listening = "https://%s:%d/" % self.server_address[:2]

    def __getattr__(self, name):
        if name == "main":
            raise AttributeError(name)
        return getattr(self.main, name)

    def finish_request(self, request, client_address):
        # The handshake happens in this request's own thread, so a slow caller blocks nobody.
        request.settimeout(20)
        try:
            secure = self.context.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return  # not HTTPS: nothing is answered
        try:
            super().finish_request(secure, client_address)
        finally:
            try:
                secure.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            secure.close()

    def handle_error(self, request, client_address):
        pass  # a dropped connection is not worth a traceback


def start(server):
    """Open the door if remote access is on. Returns the gateway, or None."""
    if not server.remote.active():
        return None
    address = server.remote.settings()["address"]
    failed = [what for ok, what, _ in server.remote.checks(address) if not ok]
    if failed:
        print("Remote access stays closed: %s." % "; ".join(failed), flush=True)
        return None
    try:
        gateway = Gateway(server)
    except (OSError, ssl.SSLError):
        print("Remote access could not start. Is %s still this computer's address?" % address, flush=True)
        return None
    threading.Thread(target=gateway.serve_forever, daemon=True).start()
    print("Remote access is on for paired devices: %s" % server.remote.listening, flush=True)
    return gateway
