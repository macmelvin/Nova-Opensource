"""A small Model Context Protocol client for local (stdio) servers.

Speaks the current revision (2026-07-28, no handshake) and falls back to the older
`initialize` handshake. This file only moves messages; what may run is decided in mcphub.py.
Written against the standard library: the official Python SDK needs a newer Python.
"""
import json
import queue
import subprocess
import threading

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
MAX_LINE = 1_000_000  # one message
MAX_TOOLS = 100
PROBE_SECONDS = 4


class MCPError(Exception):
    def __init__(self, message, code=502):
        super().__init__(message)
        self.code = code


class RPCError(MCPError):
    def __init__(self, error):
        self.rpc_code = error.get("code")
        super().__init__("The server reported an error: %s" % str(error.get("message", ""))[:200])


class Stdio:
    """One running server. A remote transport would offer the same request/notify/close."""

    def __init__(self, argv, env, cwd=None):
        try:
            self.process = subprocess.Popen(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # server logs may hold private data: never kept
                env=env, cwd=cwd, start_new_session=True)
        except OSError:
            raise MCPError("The server program could not be started.")
        self.incoming = queue.Queue(maxsize=200)
        self.counter = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(MAX_LINE + 1)
                if not line or len(line) > MAX_LINE:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    continue  # stray text on stdout
                # Only answers to our requests matter. Requests and notifications from the
                # server are ignored: a server cannot ask NOVA to do anything.
                if isinstance(message, dict) and "method" not in message:
                    try:
                        self.incoming.put_nowait(message)
                    except queue.Full:
                        break
        except (OSError, ValueError):
            pass
        self.incoming.put(None)

    def _write(self, message):
        try:
            self.process.stdin.write(json.dumps(message).encode() + b"\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise MCPError("The server stopped.")

    def notify(self, method, params=None):
        self._write({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def request(self, method, params, timeout):
        self.counter += 1
        number = self.counter
        self._write({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        while True:
            try:
                message = self.incoming.get(timeout=timeout)
            except queue.Empty:
                raise TimeoutError
            if message is None:
                self.incoming.put(None)
                raise MCPError("The server stopped, or sent more than NOVA accepts.")
            if message.get("id") != number:
                continue
            if isinstance(message.get("error"), dict):
                raise RPCError(message["error"])
            if not isinstance(message.get("result"), dict):
                raise MCPError("The server sent a reply NOVA could not read.")
            return message["result"]

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if self.process.poll() is None:
            try:
                self.process.kill()
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            self.process.stdout.close()
        except OSError:
            pass


class Session:
    """A connection that has agreed on a protocol version."""

    def __init__(self, start, timeout=20):
        """`start` launches a fresh transport."""
        self.modern = True
        self.transport = start()
        try:
            found = self.transport.request("server/discover", self._with_meta({}), PROBE_SECONDS)
            versions = found.get("supportedVersions") or []
            if MODERN not in versions:
                raise MCPError("The server uses a protocol version NOVA doesn't support.")
            self.version = MODERN
            return
        except (TimeoutError, MCPError) as err:
            if getattr(err, "rpc_code", None) == -32022:
                self.close()
                raise MCPError("The server uses a protocol version NOVA doesn't support.")
        # An older server. Some stop when asked something before `initialize`, so start afresh.
        self.close()
        self.modern = False
        self.transport = start()
        try:
            reply = self.transport.request("initialize", {
                "protocolVersion": LEGACY, "capabilities": {},
                "clientInfo": {"name": "nova", "version": "1"}}, timeout)
            self.version = str(reply.get("protocolVersion", ""))[:20]
            self.transport.notify("notifications/initialized")
        except TimeoutError:
            self.close()
            raise MCPError("The server did not answer in time.")
        except MCPError:
            self.close()
            raise

    def _with_meta(self, params):
        if not self.modern:
            return params
        return dict(params, _meta={
            "io.modelcontextprotocol/protocolVersion": MODERN,
            "io.modelcontextprotocol/clientInfo": {"name": "nova", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}})

    def request(self, method, params, timeout):
        try:
            return self.transport.request(method, self._with_meta(params), timeout)
        except TimeoutError:
            self.close()  # stop it rather than leave it running
            raise MCPError("The server did not answer within %d seconds." % timeout, 504)

    def tools(self, timeout=20):
        tools, cursor = [], None
        for _ in range(10):
            reply = self.request("tools/list", {"cursor": cursor} if cursor else {}, timeout)
            tools += [t for t in reply.get("tools") or [] if isinstance(t, dict)]
            cursor = reply.get("nextCursor")
            if not cursor or len(tools) >= MAX_TOOLS:
                break
        return tools[:MAX_TOOLS]

    def call(self, name, arguments, timeout):
        return self.request("tools/call", {"name": name, "arguments": arguments}, timeout)

    def close(self):
        self.transport.close()
