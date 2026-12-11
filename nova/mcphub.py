"""Which MCP servers exist, which tools are allowed, and every execution.

Rules enforced by this code, whatever a model or a server says:
- Nothing runs by default. A server must be added and approved in a terminal (the built-in
  demo excepted), switched on, and each tool allowed one by one.
- Approval covers one exact command. A tool permission covers one exact tool description;
  if either changes, it is switched off again.
- Choosing a tool and running it are separate. Every run needs the owner's one-time approval
  of that tool with exactly those arguments.
- Tool output is only shown. It is never fed back into choosing or running tools.
"""
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import connections, mcpclient, platforms, schema, untrusted
from .approvals import Approvals, fingerprint
from . import vault
from .auth import AuthError, write_private
from .mcpclient import MCPError
from .when import now_sg

ROOT = Path(__file__).resolve().parent.parent
DEMO = "demo"
CALL_SECONDS = 30
CALLS_PER_MINUTE = 10
MAX_OUTPUT = 20_000
HISTORY = 100
PENDING_SECONDS = 600
KEYCHAIN = "nova-mcp"
# A tool with one of these words in its name always counts as making changes.
WRITES = re.compile(r"(?:^|_|-|\.)(send|delete|remove|create|add|update|write|edit|post|put|set|move|"
                    r"upload|pay|transfer|execute|exec|run|reply|forward|cancel|insert|drop|kill|publish)"
                    r"(?:_|-|\.|$)|^(send|delete|remove|create|add|update|write|edit|post|upload|pay)", re.I)
BLOCKED = re.compile(r"whats[\s_-]?app", re.I)
BLOCKED_REASON = ("Live WhatsApp is on hold: it needs your separate approval of a connector. "
                  "NOVA won't run this server.")


def looks_like_write(tool):
    notes = tool.get("annotations") or {}
    # A server's own claim can make a tool stricter, never looser.
    split = re.sub(r"([a-z])([A-Z])", r"\1_\2", str(tool.get("name", "")))
    return bool(WRITES.search(split) or notes.get("destructiveHint") is True
                or notes.get("readOnlyHint") is False)


def command_print(server):
    return fingerprint([server.get(k) for k in
                        ("command", "args", "cwd", "secrets", "network", "write_dirs", "read_dirs")])


def tool_print(tool):
    return fingerprint([tool.get("name"), tool.get("description"), tool.get("inputSchema"),
                        tool.get("outputSchema"), tool.get("annotations")])


def readable_paths(server):
    """What a server may read among your files: its own program, and folders you granted."""
    files, folders = [], [os.path.realpath(os.path.expanduser(d))
                          for d in server.get("read_dirs") or []]
    cwd = server.get("cwd") or ""
    for part in [server.get("command", "")] + list(server.get("args", [])):
        full = os.path.join(cwd, part)
        if part and os.path.isfile(full):
            real = os.path.realpath(full)
            files += [real, os.path.abspath(full)]
    # Listing the folder a program sits in is needed to start it; the other files stay closed.
    listable = [os.path.dirname(f) for f in files] + ([os.path.realpath(cwd)] if cwd else [])
    return files + listable, folders


def sandbox_profile(server, scratch, private):
    """macOS limits for a server.

    No reading of your files, other apps' temporary files or attached drives beyond what
    readable_paths() lists; no writing outside its folders; no network unless allowed.
    """
    def each(kind, paths):
        return " ".join("(%s %s)" % (kind, json.dumps(str(p))) for p in paths)

    home = os.path.realpath(str(Path.home()))
    closed = ["/Users", home, "/Volumes", "/private/tmp", "/private/var/folders"]
    single, folders = readable_paths(server)
    writable = [scratch] + [os.path.realpath(os.path.expanduser(d)) for d in server.get("write_dirs") or []]
    secret = [os.path.join(home, n) for n in
              (".ssh", ".aws", ".gnupg", "Library/Keychains", "Library/Messages", "Library/Mail")]
    lines = [
        "(version 1)", "(allow default)", "(deny file-write*)",
        '(allow file-write* (literal "/dev/null") %s)' % each("subpath", writable),
        "(deny file-read-data %s)" % each("subpath", closed),
        "(allow file-read-data %s %s)" % (each("literal", single), each("subpath", folders + writable)),
        # Last, so that nothing above can open these.
        "(deny file-read-data %s)" % each("subpath", secret + [os.path.realpath(str(private))]),
        # Programs that could reach the Keychain, or start something outside the sandbox.
        "(deny process-exec %s)" % each(
            "literal", ["/usr/bin/security", "/usr/bin/osascript", "/usr/bin/open", "/bin/launchctl"]),
        "(deny appleevent-send)",
    ]
    if not server.get("network"):
        lines.append("(deny network*)")
        lines.append('(deny mach-lookup (global-name "com.apple.SecurityServer") '
                     '(global-name "com.apple.coreservices.launchservicesd"))')
    return "".join(lines)


class Hub:
    def __init__(self, data_dir, timeout=CALL_SECONDS, sandbox="/usr/bin/sandbox-exec"):
        self.directory = Path(data_dir)
        self.path = self.directory / "mcp.json"
        self.history_path = self.directory / "mcp-history.json"
        self.timeout = timeout
        self.sandbox = sandbox if os.access(sandbox, os.X_OK) else None
        self.approvals = Approvals()
        self.pending = {}  # id -> proposal waiting for the owner
        self.tools_seen = {}  # server id -> tools from the last connection
        self.calls = []
        self.lock = threading.RLock()
        self.running = threading.Lock()  # one tool at a time

    # --- configuration ---
    def load(self):
        saved = {}
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))["servers"]
                assert isinstance(saved, dict)
            except (OSError, ValueError, KeyError, AssertionError):
                raise MCPError("The MCP settings file is damaged: %s" % self.path, 500)
        demo = saved.get(DEMO, {})
        saved[DEMO] = {"name": "Demo business tools", "command": sys.executable,
                       "args": ["-m", "nova.mcp_demo"], "cwd": str(ROOT), "secrets": [],
                       "network": False, "write_dirs": [],
                       "read_dirs": [str(ROOT / "nova")] + [d for d in {sys.prefix, sys.base_prefix}
                                                           if d.startswith(str(Path.home()))],
                       "enabled": demo.get("enabled", False), "tools": demo.get("tools", {})}
        saved[DEMO]["approved"] = command_print(saved[DEMO])  # ships with NOVA
        return saved

    def save(self, servers):
        write_private(self.path, json.dumps({"servers": servers}, ensure_ascii=False, indent=2).encode())

    def _server(self, servers, server_id):
        if server_id not in servers:
            raise MCPError("Unknown server.", 404)
        return servers[server_id]

    @staticmethod
    def blocked(server):
        return bool(BLOCKED.search(" ".join(
            [server.get("name", ""), server.get("command", "")] + list(server.get("args", [])))))

    def _usable(self, server):
        if self.blocked(server):
            raise MCPError(BLOCKED_REASON, 403)
        if server.get("approved") != command_print(server):
            raise MCPError("This server isn't approved. In a terminal, in the NOVA folder: "
                           "python3 -m nova.mcpctl approve NAME", 403)

    # --- connecting ---
    def _environment(self, server, server_id, scratch):
        """A small environment: servers don't inherit NOVA's, and secrets come from the Keychain."""
        env = platforms.child_environment(scratch)
        for name in server.get("secrets") or []:
            env[name] = connections.read_secret(KEYCHAIN, "%s/%s" % (server_id, name))
        return env

    def _session(self, server_id, server, scratch):
        # Without a sandbox an added server could read everything you can. Only the demo,
        # which is part of NOVA, runs there.
        if not self.sandbox and not platforms.is_mac() and server_id != DEMO:
            raise MCPError("Added MCP servers can't run on this system yet: NOVA has no way to "
                           "limit what they can reach. They work on a Mac.", 403)
        try:
            env = self._environment(server, server_id, scratch)
        except connections.ConnectionsError:
            raise MCPError("A saved key for this server is missing from the Keychain.", 502)
        argv = [server["command"]] + list(server.get("args", []))
        if self.sandbox:
            argv = [self.sandbox, "-p", sandbox_profile(server, scratch, self.directory)] + argv
        return mcpclient.Session(lambda: mcpclient.Stdio(argv, env, server.get("cwd") or scratch))

    def _with_session(self, server_id, server, action):
        """Start the server, do one thing, stop it. Nothing is left running."""
        with tempfile.TemporaryDirectory(prefix="nova-mcp-") as folder:
            session = self._session(server_id, server, os.path.realpath(folder))
            try:
                return action(session)
            finally:
                session.close()

    def test(self, server_id):
        """Connect, list the tools, disconnect."""
        with self.lock:
            server = self._server(self.load(), server_id)
        self._usable(server)
        started = time.time()
        try:
            version, tools = self._with_session(server_id, server, lambda s: (s.version, s.tools()))
        except MCPError as err:
            self._record(server_id, "", "connection failed", started, error=str(err))
            raise
        tools = [t for t in tools if isinstance(t.get("name"), str)
                 and re.fullmatch(r"[A-Za-z0-9_.\-]{1,64}", t["name"])]
        with self.lock:
            self.tools_seen[server_id] = {t["name"]: t for t in tools}
        self._record(server_id, "", "connected", started)
        return {"version": version, "tools": len(tools)}

    # --- what the screen shows ---
    def overview(self):
        with self.lock:
            servers = []
            for server_id, server in self.load().items():
                tools = []
                for name, tool in self.tools_seen.get(server_id, {}).items():
                    tools.append({"name": name,
                                  "description": untrusted.normalise(tool.get("description", ""))[:300],
                                  "writes": looks_like_write(tool),
                                  "permission": self._permission(server, name, tool),
                                  "parameters": list((tool.get("inputSchema") or {}).get("properties", {}))})
                servers.append({
                    "id": server_id, "name": server["name"], "demo": server_id == DEMO,
                    "command": " ".join([server["command"]] + server.get("args", [])),
                    "network": bool(server.get("network")), "sandboxed": bool(self.sandbox),
                    "approved": server.get("approved") == command_print(server),
                    "blocked": BLOCKED_REASON if self.blocked(server) else "",
                    "enabled": bool(server.get("enabled")), "connected": server_id in self.tools_seen,
                    "allowed": sum(1 for p in server.get("tools", {}).values() if p.get("mode") != "off"),
                    "tools": tools})
            self._expire()
            return {"servers": servers, "pending": list(self.pending.values()), "history": self.history()}

    @staticmethod
    def _permission(server, name, tool):
        granted = server.get("tools", {}).get(name)
        if not granted or granted.get("print") != tool_print(tool):
            return "off"  # new or changed tools are off
        mode = granted.get("mode", "off")
        return "write" if mode == "read" and looks_like_write(tool) else mode

    def enable(self, server_id, enabled):
        with self.lock:
            servers = self.load()
            server = self._server(servers, server_id)
            if enabled:
                self._usable(server)
            server["enabled"] = bool(enabled)
            if not enabled:
                self.pending = {k: p for k, p in self.pending.items() if p["server"] != server_id}
            self.save(servers)
        if enabled:
            self.test(server_id)

    def allow(self, server_id, name, mode):
        if mode not in ("off", "read", "write"):
            raise MCPError("Unknown permission.", 400)
        with self.lock:
            servers = self.load()
            server = self._server(servers, server_id)
            tool = self.tools_seen.get(server_id, {}).get(name)
            if not tool:
                raise MCPError("Test the connection first.", 409)
            if mode == "read" and looks_like_write(tool):
                raise MCPError("This tool can change things, so it can't be marked read-only.", 400)
            server.setdefault("tools", {})[name] = {"mode": mode, "print": tool_print(tool)}
            self.pending = {k: p for k, p in self.pending.items()
                            if (p["server"], p["tool"]) != (server_id, name)}
            self.save(servers)

    def usable_tools(self):
        """Everything the owner has switched on. This is all a model ever gets to see."""
        with self.lock:
            found = []
            for server_id, server in self.load().items():
                if (not server.get("enabled") or self.blocked(server)
                        or server.get("approved") != command_print(server)):
                    continue
                for name, tool in self.tools_seen.get(server_id, {}).items():
                    mode = self._permission(server, name, tool)
                    if mode != "off":
                        found.append({"server": server_id, "name": name, "mode": mode, "tool": tool})
            return found

    def reconnect_enabled(self):
        """Learn the tools of switched-on servers after a restart."""
        for server_id, server in self.load().items():
            if server.get("enabled") and server_id not in self.tools_seen:
                try:
                    self.test(server_id)
                except MCPError:
                    pass  # shown in the history

    # --- proposing and running ---
    def _find(self, server_id, name):
        for item in self.usable_tools():
            if (item["server"], item["name"]) == (server_id, name):
                return item
        raise MCPError("That tool isn't switched on.", 403)

    def _expire(self):
        old = time.time() - PENDING_SECONDS
        self.pending = {k: p for k, p in self.pending.items() if p["created"] > old}

    def propose(self, server_id, name, arguments):
        """Check a call and put it in front of the owner. Runs nothing."""
        with self.lock:
            item = self._find(server_id, name)
            if not isinstance(arguments, dict) or len(json.dumps(arguments)) > 5000:
                raise MCPError("The details for this tool are missing or too large.", 400)
            wrong = schema.problems(arguments, item["tool"].get("inputSchema") or {"type": "object"})
            if wrong:
                raise MCPError("These details don't fit the tool: %s." % "; ".join(wrong[:3]), 400)
            self._expire()
            if len(self.pending) >= 10:
                raise MCPError("Ten requests are already waiting. Approve or dismiss one.", 429)
            proposal = {"id": secrets.token_hex(8), "server": server_id, "tool": name,
                        "server_name": self.load()[server_id]["name"], "arguments": arguments,
                        "writes": item["mode"] == "write", "created": time.time()}
            self.pending[proposal["id"]] = proposal
            return proposal

    def _content(self, proposal, item):
        return [proposal["server"], proposal["tool"], proposal["arguments"], tool_print(item["tool"])]

    def review(self, proposal_id):
        """Step one: show exactly what will run, and issue a one-time approval."""
        with self.lock:
            self._expire()
            proposal = self.pending.get(proposal_id)
            if not proposal:
                raise MCPError("That request is gone. Ask again.", 404)
            item = self._find(proposal["server"], proposal["tool"])
            token = self.approvals.grant(proposal_id, self._content(proposal, item))
            return dict(proposal, approval=token)

    def dismiss(self, proposal_id):
        with self.lock:
            self.pending.pop(proposal_id, None)
            self.approvals.revoke(proposal_id)

    def run(self, proposal_id, approval):
        """Step two. Runs once; a failure is reported, never retried."""
        if not self.running.acquire(blocking=False):
            raise MCPError("Another tool is running.", 409)
        try:
            with self.lock:
                proposal = self.pending.get(proposal_id)
                if not proposal:
                    raise MCPError("That request is gone. Ask again.", 404)
                item = self._find(proposal["server"], proposal["tool"])
                if not self.approvals.use(approval, proposal_id, self._content(proposal, item)):
                    raise MCPError("Not approved. Review the request again.", 403)
                now = time.time()
                self.calls = [t for t in self.calls if now - t < 60]
                if len(self.calls) >= CALLS_PER_MINUTE:
                    raise MCPError("Too many tool runs in a minute.", 429)
                self.calls.append(now)
                del self.pending[proposal_id]
                server = self.load()[proposal["server"]]
            return self._execute(proposal, server, item)
        finally:
            self.running.release()

    def _execute(self, proposal, server, item, raw=False):
        started = time.time()
        server_id, name = proposal["server"], proposal["tool"]
        sent = []

        def call(session):
            # The server may have changed since the owner allowed this tool.
            current = next((t for t in session.tools() if t.get("name") == name), None)
            if not current or tool_print(current) != tool_print(item["tool"]):
                with self.lock:
                    self.tools_seen.pop(server_id, None)
                raise MCPError("The tool changed since you allowed it. Test the connection and "
                               "allow it again.", 409)
            sent.append(True)
            return session.call(name, proposal["arguments"], self.timeout)

        try:
            result = self._with_session(server_id, server, call)
            text = self._output(result, item["tool"])
        except MCPError as err:
            message = str(err)
            if sent and proposal["writes"]:
                message += " It may or may not have taken effect; NOVA will not retry."
            self._record(server_id, name, "failed", started, proposal, message)
            raise MCPError(message, err.code)
        failed = result.get("isError") is True
        self._record(server_id, name, "tool reported an error" if failed else "done", started, proposal)
        if raw:
            return result, text
        return {"ok": not failed, "output": text, "tool": name,
                "warning": "This output contains text aimed at an AI. NOVA does not act on it."
                if any(untrusted.is_instruction(line) for line in text.splitlines()) else ""}

    @staticmethod
    def _output(result, tool):
        content = result.get("content", [])
        if result.get("resultType") == "input_required" or not isinstance(content, list):
            raise MCPError("The tool asked for something NOVA doesn't support.")
        wanted = tool.get("outputSchema")
        if wanted and not result.get("isError"):
            if schema.problems(result.get("structuredContent"), wanted):
                raise MCPError("The tool's answer didn't match what it promised.")
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, dict):
                parts.append("(%s content, not shown)" % str(block.get("type", "unknown"))[:20])
        if not parts and "structuredContent" in result:
            parts = [json.dumps(result["structuredContent"], ensure_ascii=False)]
        return "\n".join(parts)[:MAX_OUTPUT]

    # --- automations: read-only tools only -------------------------------------
    def check_automation(self, server_id, name, arguments, unattended):
        """May an automation use this tool? Raises with the reason if not."""
        if server_id not in self.tools_seen:
            self.reconnect_enabled()
        item = self._find(server_id, name)
        server = self.load()[server_id]
        if item["mode"] != "read" or looks_like_write(item["tool"]):
            raise MCPError("Automations can only use tools you set to Read-only (%s)." % name, 403)
        wrong = schema.problems(arguments, item["tool"].get("inputSchema") or {"type": "object"})
        if wrong:
            raise MCPError("These details don't fit the tool: %s." % "; ".join(wrong[:3]), 400)
        if unattended:
            if not self.sandbox:
                raise MCPError("This computer has no sandbox, so MCP tools can't run unattended.", 403)
            if server.get("network") or server.get("write_dirs") or server.get("secrets"):
                raise MCPError("%s has network access, writable folders or keys, so it can't run "
                               "unattended." % server["name"], 403)
        return item, server

    def read_for_automation(self, server_id, name, arguments, unattended):
        """Run a read-only tool for an automation. Returns a list of items (data only)."""
        if not self.running.acquire(timeout=self.timeout):
            raise MCPError("Another tool is running.", 409)
        try:
            item, server = self.check_automation(server_id, name, arguments, unattended)
            proposal = {"server": server_id, "tool": name, "arguments": arguments, "writes": False}
            result, text = self._execute(proposal, server, item, raw=True)
            if result.get("isError") is True:
                raise MCPError("The tool %s reported an error." % name)
            data = result.get("structuredContent")
            if isinstance(data, dict):
                data = data.get("items")
            if isinstance(data, list):
                return data[:100]
            return [line.strip() for line in text.splitlines() if line.strip()][:100]
        finally:
            self.running.release()

    # --- history: what ran and how it went, never the details or the output ---
    def history(self):
        try:
            return json.loads(vault.read_text(self.history_path))[-30:][::-1]
        except (OSError, ValueError, AuthError):
            return []

    def _record(self, server_id, tool, status, started, proposal=None, error=""):
        with self.lock:
            try:
                entries = json.loads(vault.read_text(self.history_path))
            except (OSError, ValueError, AuthError):
                entries = []
            for value in (proposal or {}).get("arguments", {}).values():
                if isinstance(value, str) and len(value) > 2:
                    error = error.replace(value, "…")
            entries.append({
                "time": now_sg().strftime("%Y-%m-%d %H:%M"), "server": server_id, "tool": tool,
                "status": status, "ms": int((time.time() - started) * 1000),
                "fields": sorted((proposal or {}).get("arguments", {})), "error": error[:300]})
            vault.write(self.history_path, json.dumps(entries[-HISTORY:]).encode())


# --- Qwen ------------------------------------------------------------------------
CHOOSE = (
    "Pick the tool that handles the user's request. Reply with the tool's name. If the request is "
    "chat, general knowledge, or no tool does it, reply none."
)
FILL = (
    "You fill in the details for one tool from the user's request. Use only what the request says; "
    "copy names and text exactly. Leave out optional details that were not given."
)


def choose(engine, request, tools):
    """Which tool fits, and with what details. Returns (item, arguments) or (None, None).

    This only suggests. The result still goes through propose() and the owner's approval.
    """
    if not tools:
        return None, None
    # Names work far better than numbers for a small model. Two servers may share a name.
    labels = {}
    for item in tools:
        label = item["name"]
        if label in labels or label == "none":
            label = "%s.%s" % (item["server"], label)
        labels[label] = item
    listing = "\n".join("- %s: %s" % (
        label, " ".join(untrusted.scrub(item["tool"].get("description", "")).split())[:200])
        for label, item in labels.items())
    allowed = list(labels) + ["none"]
    reply = engine.complete_json(
        [{"role": "system", "content": CHOOSE},
         {"role": "user", "content": "Tools:\n%s\n\nRequest: %s" % (listing, request)}],
        {"type": "object", "properties": {"tool": {"type": "string", "enum": allowed}},
         "required": ["tool"]})
    picked = _json(reply).get("tool")
    if picked not in labels:
        return None, None
    item = labels[picked]
    wanted = item["tool"].get("inputSchema") or {"type": "object", "properties": {}}
    if not wanted.get("properties"):
        return item, {}
    reply = engine.complete_json(
        [{"role": "system", "content": FILL},
         {"role": "user", "content": "Tool: %s\nDetails it takes: %s\n\nRequest: %s" % (
             item["name"], json.dumps(wanted["properties"])[:2000], request)}], wanted)
    arguments = _json(reply)
    # Drop empty optional values the model padded in.
    required = wanted.get("required", [])
    return item, {k: v for k, v in arguments.items() if k in required or v not in ("", None)}


def _json(text):
    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def handle(hub, engine, operation, body):
    server, name, proposal = (body.get(k) if isinstance(body.get(k), str) else ""
                              for k in ("server", "tool", "proposal"))
    if operation == "overview":
        hub.reconnect_enabled()
        return hub.overview()
    if operation == "test":
        return hub.test(server)
    if operation == "enable":
        hub.enable(server, body.get("enabled") is True)
        return {"ok": True}
    if operation == "allow":
        hub.allow(server, name, body.get("mode"))
        return {"ok": True}
    if operation == "propose":
        return hub.propose(server, name, body.get("arguments"))
    if operation == "ask":
        request = body.get("request")
        if not isinstance(request, str) or not 0 < len(request.strip()) <= 500:
            raise MCPError("Ask in up to 500 characters.", 400)
        hub.reconnect_enabled()
        tools = hub.usable_tools()
        if not tools:
            raise MCPError("No tools are switched on yet.", 409)
        item, arguments = choose(engine, request.strip(), tools)
        if not item:
            return {"proposal": None, "message": "None of the switched-on tools fits that request."}
        try:
            return {"proposal": hub.propose(item["server"], item["name"], arguments), "message": ""}
        except MCPError as err:
            if err.code != 400:
                raise
            return {"proposal": None, "message": "Qwen picked %s but couldn't fill it in. %s Try "
                    "giving the details in your request." % (item["name"], err)}
    if operation == "review":
        return hub.review(proposal)
    if operation == "dismiss":
        hub.dismiss(proposal)
        return {"ok": True}
    if operation == "run":
        return hub.run(proposal, body.get("approval"))
    raise MCPError("Not found.", 404)
