# NOVA

A local-first AI assistant powered by Qwen. Chat with formatted, streamed replies, Smart Tasks with reminders, and personal memory you control (English and Chinese).
Inference runs on your own computer through [Ollama](https://ollama.com): no API key, no
per-token charges.

**Status:** 0.31.0, not production ready. See the [acceptance checklist](docs/ACCEPTANCE.md), [release readiness](docs/RELEASE-READINESS.md) and the [customer edition](docs/CUSTOMER.md).

## Requirements

- macOS on Apple Silicon with 16 GB RAM (what it has been tested on)
- Ollama 0.40 or later
- Python 3.9 or later (standard library only)
- The model, about 4 GB: `ollama pull qwen3.5:4b` (Apache 2.0)
- Optional larger model, about 7.6 GB: `ollama pull qwen3.5:9b`, then
  `NOVA_MODEL=qwen3.5:9b ./run.sh`. See [the comparison](docs/MODEL-COMPARISON.md)

## Run

```bash
cd ~/Projects/nova-opensource
./run.sh
```

Open http://127.0.0.1:8830/. Press Ctrl+C to stop. The first reply takes a few seconds while the
model loads.

| Setting | Default |
|---|---|
| `NOVA_PORT` | `8830` |
| `NOVA_MODEL` | `qwen3.5:4b` |
| `NOVA_CONTEXT_TOKENS` | `8192` |
| `NOVA_MAX_REPLY_TOKENS` | `1024` |
| `NOVA_DATA_DIR` | `./data` |

## Interface

NOVA follows the V2.0 design: a sidebar for Today, Chat, Calendar, Email, Tasks, Memory, AI Brain, WhatsApp (demo)
and Settings. Choose Match Mac, Light or Dark under Settings. Details: [docs/UI-V2.md](docs/UI-V2.md).
Roadmap: [docs/PARITY.md](docs/PARITY.md).

## Tasks

Type `Remind me to call Ali tomorrow at 3pm` or `提醒我明天下午三点开会`, check the form and save.
Say `every Monday` or `每天` to repeat a task. Tasks can be started, snoozed, filtered and
sorted. Reminders work only while NOVA is running. Details: [Smart Tasks](docs/SMART-TASKS.md).

## Daily briefing

Open **Today**, or ask `Give me today's briefing` / `今天的简报`. You can also set a daily
notification there. Details: [Daily briefing](docs/BRIEFING.md).

## After an update

Restart NOVA (Ctrl+C, then `./run.sh`) and reload the page. Security details:
[Security](docs/SECURITY.md).

## Passcode and WhatsApp

Run `python3 -m nova.auth` to set a passcode. The WhatsApp tab then works with **made-up
messages only**; no real number is connected. Details: [WhatsApp](docs/WHATSAPP.md).

## Settings and status

The **Settings** tab shows the model, passcode, FileVault, search and voice state.
[What works and what's missing](docs/PARITY.md) · [Protecting your data](docs/DATA-PROTECTION.md)

## Other devices

NOVA is local-only. You can optionally let your own phone or another computer reach it
over an encrypted connection; this is off until you turn it on. See
[docs/REMOTE.md](docs/REMOTE.md).

## Install on a Mac

NOVA can be built as a normal Mac app with a DMG installer (`python3 tools/build_mac.py`),
with a setup screen, safe data copying and signed updates. See
[docs/INSTALL.md](docs/INSTALL.md).

## Always-on hosting

NOVA can run as a background service on a Mac that stays on: see
[docs/MAC-MINI.md](docs/MAC-MINI.md) (simulated; not yet tried on a Mac mini).

## macOS and Windows

NOVA is tested on Apple Silicon Macs. Windows support is written but **not yet tested on
Windows**. See [docs/PLATFORMS.md](docs/PLATFORMS.md) for what works where and the
hardware you need.

## Backup

The **Backup** screen makes encrypted, verified backups to a folder you choose (a OneDrive
folder works), on demand or on a schedule, and restores them. See
[docs/BACKUP.md](docs/BACKUP.md).

## System Health

The **System Health** screen shows the computer, the model and every integration, with
warnings, automation history and a diagnostic report that leaves out private data. See
[docs/HEALTH.md](docs/HEALTH.md).

## Smart Inbox

One list of what needs attention from email, calendar, tasks, automations and MCP tools, with
security warnings, snooze and archive. Anything it suggests waits for your approval. WhatsApp in
it is demo only. See [docs/INBOX.md](docs/INBOX.md).

## Calendar and email

Both start with made-up demo data and need a passcode. To connect real accounts (read-only at
first): `python3 -m nova.connect`. Details: [Calendar and email](docs/CALENDAR-EMAIL.md).

## Automations

Reports and trackers that run on a schedule, on an event or when you ask. They read and report; they never send or delete. See [docs/AUTOMATION.md](docs/AUTOMATION.md).

## MCP tools

NOVA can use local MCP servers. Everything is off until you approve it, and every run asks first. See [docs/MCP.md](docs/MCP.md).

## Web search

Say `Search the web for …` or tick **Search the web**. You approve the exact query before it
is sent. Searches Wikipedia by default. Details: [Web search](docs/WEB.md).

## AI Brain

Open the **Brain** tab, add a folder of your documents, then ask questions with
**Use my documents** ticked. Local, with sources; your folders are only read. Reads Markdown,
text, CSV, HTML, Word, Excel, PowerPoint and PDF. Keep Personal, Business and client knowledge
in separate workspaces, and write encrypted notes with version history. Details:
[AI Brain](docs/BRAIN.md) and [Workspaces](docs/WORKSPACES.md).

## Voice

Run `tools/setup_voice.sh` once, restart NOVA, then hold 🎤 to talk. Tick **Speak replies**
to hear answers. Everything runs on this Mac. Details: [Voice](docs/VOICE.md).

## Memory

Say `Remember that I prefer short answers` or `记住我住在淡滨尼`, or open the Memory tab.
Details: [Memory](docs/MEMORY.md).

## Privacy

- NOVA listens on `127.0.0.1` only and refuses a model server on any other host.
- `run.sh` starts Ollama with cloud features disabled (`OLLAMA_NO_CLOUD=1`). If Ollama is
  already running, `run.sh` uses it with whatever settings it has.
- Conversations, tasks and memories are stored unencrypted in `data/`, which Git ignores.
- The internet is used only for a web search you have approved; only that query is sent.

## Layout

| Path | Purpose |
|---|---|
| `nova/engine.py` | `Engine` interface and the Ollama implementation. Add other backends here |
| `nova/server.py` | Web server, API, streaming |
| `nova/store.py` | Conversation files |
| `nova/tasks.py`, `when.py`, `extract.py` | Tasks, date rules, reading a task from a sentence |
| `nova/memory.py` | Personal memory |
| `nova/voice.py` | Speech recognition and spoken replies |
| `nova/knowledge.py` | AI Brain: document index and search |
| `nova/websearch.py` | Web search providers and safety limits |
| `nova/auth.py` | Passcode, sessions and encryption |
| `nova/whatsapp.py` | WhatsApp reading, drafts and approved sending (demo connector) |
| `nova/untrusted.py` | Strips planted instructions from memories, documents and web text |
| `nova/static/` | Interface |
| `docs/EVALUATION.md` | Measured performance, test evidence, known limitations |

## Test

```bash
python3 -m unittest discover -s tests -t .   # no model needed
node tests/markdown_test.js                  # Markdown formatting and safety
python3 tools/e2e.py                         # live chat; stop Ollama first
python3 tools/e2e_tasks.py                   # live tasks; stop Ollama first
python3 tools/e2e_memory.py                  # live memory; stop Ollama first
python3 tools/e2e_voice.py                   # live voice; stop Ollama first
python3 tools/e2e_brain.py                   # live AI Brain; stop Ollama first
python3 tools/e2e_web.py                     # live web search; needs internet
python3 tools/adversarial.py                 # planted-instruction attacks; needs Ollama
python3 tools/e2e_whatsapp.py                # live WhatsApp demo; needs Ollama
python3 tools/benchmark.py qwen3.5:4b        # Ollama must be running
```

## Licence

Apache License 2.0, copyright 2026 Bricks2Clicks-Consulting. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
