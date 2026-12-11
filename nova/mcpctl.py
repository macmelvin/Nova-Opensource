"""Add and approve MCP servers. Run in a terminal: python3 -m nova.mcpctl

  list                        servers NOVA knows about
  add NAME -- COMMAND ARGS    add a local server (not approved yet)
  import [FILE]               add servers from a Claude config file (never copies keys)
  approve NAME                allow NOVA to run that exact command
                              (--network if it needs it; --read FOLDER for files it must read)
  secret NAME VARIABLE        save a key for a server in the macOS Keychain
  remove NAME                 forget a server and its keys

Nothing runs until you approve it, switch it on in NOVA, and allow its tools one by one.
"""
import getpass
import json
import os
import re
import shutil
import sys
from pathlib import Path

from . import config, connections, mcphub, platforms

CLAUDE_CONFIG = (Path(os.environ.get("APPDATA", str(Path.home()))) / "Claude" if platforms.is_windows()
                 else Path.home() / "Library/Application Support/Claude") / "claude_desktop_config.json"


def identifier(name):
    found = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    if not found or found == mcphub.DEMO:
        raise SystemExit("Choose another name.")
    return found


def entry(name, command, args, cwd=""):
    return {"name": name, "command": shutil.which(command) or command, "args": list(args), "cwd": cwd,
            "secrets": [], "network": False, "write_dirs": [], "read_dirs": [], "enabled": False, "tools": {},
            "approved": ""}


def import_config(servers, path):
    """Copy names and commands only. Returns lines describing what happened."""
    try:
        found = json.loads(Path(path).read_text(encoding="utf-8"))["mcpServers"]
        assert isinstance(found, dict)
    except (OSError, ValueError, KeyError, AssertionError):
        raise SystemExit("No MCP servers found in %s" % path)
    report = []
    for name, settings in found.items():
        server_id = identifier(name)
        if server_id in servers:
            report.append("%s: already there, left as it is" % name)
        elif not isinstance(settings, dict) or not isinstance(settings.get("command"), str):
            report.append("%s: skipped (only local servers are supported)" % name)
        else:
            servers[server_id] = entry(name, settings["command"], map(str, settings.get("args") or []))
            note = "added, not approved"
            if settings.get("env"):
                note += "; keys not copied (%s)" % ", ".join(sorted(settings["env"]))
            if mcphub.Hub.blocked(servers[server_id]):
                note += "; blocked: live WhatsApp is on hold"
            report.append("%s: %s" % (name, note))
    return report


def read_folder(text):
    """A folder a server may read. Never your whole home folder or anything above it."""
    folder = os.path.realpath(os.path.expanduser(text))
    home = os.path.realpath(str(Path.home()))
    if not os.path.isdir(folder) or platforms.inside(home, folder):
        raise SystemExit("Choose one specific folder, not %s." % text)
    return folder


def confirm(question):
    if input(question + " Type yes to continue: ").strip().lower() != "yes":
        raise SystemExit("Nothing changed.")


def main(argv):
    os.umask(0o077)
    hub = mcphub.Hub(config.DATA_DIR)
    servers = hub.load()
    command, rest = (argv[0], argv[1:]) if argv else ("list", [])

    def chosen():
        server_id = rest[0] if rest else ""
        if server_id not in servers or server_id == mcphub.DEMO:
            raise SystemExit("No server called %r. See: python3 -m nova.mcpctl list" % server_id)
        return server_id, servers[server_id]

    if command == "list":
        for server_id, s in servers.items():
            state = ("blocked" if hub.blocked(s) else "approved" if s["approved"] == mcphub.command_print(s)
                     else "not approved")
            print("%-20s %-13s %s" % (server_id, state, " ".join([s["command"]] + s["args"])))
        print("\n" + __doc__.split("\n\n", 1)[1])
        return
    if command == "add" and len(rest) >= 3 and rest[1] == "--":
        server_id = identifier(rest[0])
        servers[server_id] = entry(rest[0], rest[2], rest[3:])
        print("Added %s. Approve it with: python3 -m nova.mcpctl approve %s" % (server_id, server_id))
    elif command == "import":
        print("\n".join(import_config(servers, rest[0] if rest else CLAUDE_CONFIG)))
    elif command == "approve":
        server_id, s = chosen()
        if hub.blocked(s):
            raise SystemExit(mcphub.BLOCKED_REASON)
        s["network"] = "--network" in rest
        s["read_dirs"] = [read_folder(rest[i + 1]) for i, a in enumerate(rest[:-1]) if a == "--read"]
        print("\nThis program will run on your Mac:\n  %s" % " ".join([s["command"]] + s["args"]))
        print("Network: %s. It writes only to a temporary folder." % ("allowed" if s["network"] else "blocked"))
        print("Of your files it can read only its own program%s."
              % (" and: " + ", ".join(s["read_dirs"]) if s["read_dirs"] else ""))
        confirm("Only approve software you trust.")
        s["approved"] = mcphub.command_print(s)
    elif command == "secret" and len(rest) == 2 and re.fullmatch(r"[A-Z_][A-Z0-9_]*", rest[1]):
        server_id, s = chosen()
        value = getpass.getpass("Value of %s (hidden): " % rest[1])
        connections.store_secret(mcphub.KEYCHAIN, "%s/%s" % (server_id, rest[1]), value)
        s["secrets"] = sorted(set(s["secrets"]) | {rest[1]})
        print("Saved. Approve the server again to use it.")
    elif command == "remove":
        server_id, s = chosen()
        for name in s["secrets"]:
            connections.delete_secret(mcphub.KEYCHAIN, "%s/%s" % (server_id, name))
        del servers[server_id]
    else:
        raise SystemExit(__doc__)
    hub.save(servers)


if __name__ == "__main__":
    main(sys.argv[1:])
