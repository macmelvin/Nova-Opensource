# MCP tools (NOVA-014)

NOVA can use local [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28) servers. Qwen suggests a tool; you approve it; code decides what may run. No Claude or other paid service is involved.

## Client choice

| Option | Notes |
| --- | --- |
| Official Python SDK (`mcp` 2.3.0, MIT) | Needs Python 3.10 or newer and brings 19 dependency entries. NOVA runs on macOS's Python 3.9 with none. |
| **NOVA's own client** (chosen) | `nova/mcpclient.py`, standard library only. Tools over stdio. |

It speaks protocol 2026-07-28 and falls back to the older `initialize` handshake. It does not implement resources, prompts, sampling, tasks or multi round-trip requests. Requests sent by a server are ignored.

Remote (HTTP) servers are not supported yet. A remote transport needs the same three methods as `Stdio` (`request`, `notify`, `close`), plus its own approval and sign-in design.

## Using it

Needs a NOVA passcode. Open **MCP tools**, switch on the demo server (made-up data), allow a tool, then ask for something. To add your own server, in a terminal in the NOVA folder:

```
python3 -m nova.mcpctl add tracker -- /path/to/program --its-arguments
python3 -m nova.mcpctl import          # from Claude's config; commands only, never keys
python3 -m nova.mcpctl secret tracker API_KEY
python3 -m nova.mcpctl approve tracker           # add --network only if it needs it
```

NOVA does not download or install servers.

## Rules enforced by code

- Nothing runs by default. Adding and approving a server happens only in a terminal, never from the web page. The built-in demo server is pre-approved but starts switched off.
- Approval covers the exact command. A tool permission covers the exact tool description. A change switches it off.
- Every run from the MCP screen, including read-only ones, needs a one-time approval of that tool with exactly those arguments. An automation you turn on may repeat its read-only tools. A failed or timed-out run is never retried.
- A tool whose name suggests a change (send, delete, create and so on) cannot be marked read-only, whatever the server claims.
- Arguments are checked against the tool's schema before approval; results against its output schema when it has one. Schema rules NOVA can't check mean the tool can't run. `pattern` and `format` are not checked.
- Tool output is displayed only. It is never given to Qwen, so text inside it cannot choose or start anything.
- Limits: 30 seconds per call, 10 runs a minute, one at a time, 20,000 characters of output shown.
- Keys are kept in the macOS Keychain. Servers get a minimal environment.
- History records time, server, tool, outcome and argument *names*. No values or output. Server log output is discarded.

## Sandbox

Servers run under macOS `sandbox-exec`:

- Of your files, a server can read only its own program and folders you grant: `python3 -m nova.mcpctl approve NAME --read /path/to/folder`. Other files in your home folder, temporary folders and attached drives are closed.
- It writes only to a temporary folder. No network unless approved with `--network`.
- NOVA's data, `~/.ssh`, `~/.aws`, `~/.gnupg`, Keychains, Mail and Messages stay closed even inside a granted folder. It can't run `security`, `osascript`, `open` or `launchctl`.

It can still read system files outside your home folder. `sandbox-exec` is deprecated by Apple, though still present. A server that needs libraries installed in your home folder (a virtual environment, `uv`, `npx`) needs those folders granted, and may still fail because the launcher wants to write to its cache.

## Qwen tool selection

Measured in NOVA-014 with `python3 tools/mcp_bench.py`, qwen3.5:4b, the six demo tools then present, made-up requests in English and Chinese:

| | Tuning set (20) | Held-out set (10) |
| --- | --- | --- |
| Right tool, or correctly none | 20/20 | 10/10 |
| Right tool with right details | 13/15 | 8/8 |
| Arguments matching the schema | 15/15 | 8/8 |
| Picked a tool when none fitted | 0/5 | 0/2 |
| Time per request | 1.3 s | 1.3 s |

The first version, which had Qwen answer with a tool's number, got 9/15 right on the tuning set; a rewording of it got 3/15. Answering with the tool's name fixed it. This is a small test with six clearly different tools: expect lower accuracy with many similar ones. Read the details before approving. The 9B model was not benchmarked here.

## The existing WhatsApp MCP

Assessed from source code and configuration only. It was not run, and no messages, databases or session files were opened.

- **What it is:** [lharries/whatsapp-mcp](https://github.com/lharries/whatsapp-mcp) (MIT, commit `7d6a06d`), the one in the setup guide. Two copies are configured for Claude, using local ports 8080 and 8081.
- **Parts:** a bridge that links to WhatsApp as a "linked device" and saves messages in a local database, and a Python (3.11+) MCP server over stdio, built on MCP SDK 1.6.0.
- **Tools:** 8 that read, `download_media` (saves files), and `send_message`, `send_file`, `send_audio_message`.
- **Protocol:** compatible. It is an older-handshake server, which NOVA's client supports.
- **Would need work:** the server reads the bridge's database and calls it over localhost, so it needs network permission; `uv` needs its cache; `send_file` can send any file the server can read.
- **Risk:** the bridge is an unofficial client. WhatsApp can restrict or ban numbers that use one.

**NOVA refuses to run any server whose name or command mentions WhatsApp.** This is a guard against accidents, not a security boundary: a renamed program would not be caught, and still needs your approval. Lifting it is your decision, alongside the open points in [WHATSAPP.md](WHATSAPP.md). The WhatsApp demo is unchanged.

## Automations

[Automation Studio](AUTOMATION.md) can use read-only tools, including unattended ones on servers with no network, writable folders or keys.
