# Automation Studio (NOVA-015)

An automation **reads** sources, optionally has the local Qwen process them, and **writes** a report or tracker inside NOVA. It has no step that sends, deletes or changes anything else.

## Using it

Needs a NOVA passcode. Open **Automations**, then either describe one ("Every weekday at 8am, summarise my tasks and calendar") or pick a template. Check it, save it, press **Run now**, and **Turn on** if you want it to run by itself.

The templates use made-up data. The operations report, project tracker and attendance tracker read the demo MCP server, so first switch it on in **MCP tools** and set `list_projects` and `list_attendance` to Read-only.

| Part | Choices |
| --- | --- |
| When | Run button only; a time on chosen days; every N minutes (5 or more); new unread email; task becomes overdue; calendar changes |
| Reads | Tasks, calendar, one email account per source, AI Brain search, read-only MCP tools |
| AI | None, summarise, classify into your labels, extract named details |
| Result | Report, or tracker (remembers items, marks new, updated and gone), totals, task suggestions |
| Manage | Edit, duplicate, delete, turn on or off, run now |

When you describe one in words, code reads the timing and which sources you named; Qwen picks the rest and a name. Nothing is saved until you save it.

## When it runs

- Only while NOVA is running, and **only after you have unlocked it once since it started** (results are encrypted with your passcode's key). It keeps running if the screen locks.
- Events are checked every 30 seconds. What already exists when you turn one on is not treated as new.
- **Missed runs** (Mac asleep or off): made up once, however many were missed, or skipped if you chose that. More than 10 minutes late counts as missed.
- **No duplicates:** each scheduled time is claimed on disk before running. Tracker items are matched by identity, and unchanged items aren't sent to Qwen again.
- A run cut off by a restart is marked *interrupted* and not repeated.
- Limits: 5 minutes a run (checked between steps), 40 items per source, 20 model calls per run, 30 automations.
- A failed automatic run sends a notification. Three failures in a row turn the automation off.

## Permissions

- New and imported automations are off. Turning one on shows exactly what it will read, and covers only that configuration. Any change other than the name turns it off.
- MCP tools must be set to Read-only. To run unattended, the server must also have no network, no writable folders, no keys, and run in the sandbox.
- What a run reads is treated as data: sentences addressed to an AI are removed before Qwen sees them, labels are limited to yours, extracted details must appear in the source, and nothing read can start or change anything.
- Emails that look like tricks (different reply address, asking for passwords) are flagged and never suggested as tasks.
- Task suggestions are only added when you press **Add as task** and save.

## Files

| Path under `data/automations/` | Contents | Portable? |
| --- | --- | --- |
| `workflows.json` | The automations | Yes |
| `local.json` | What is on, run history (no content) | No: this computer only |
| `outputs/*.vault` | Reports and trackers, encrypted | Yes, with your passcode |
| `claims/` | Scheduled times already run | No |

## Tested with Qwen 4B

`python3 tools/studio_check.py`: creation from plain words chose the right sources and output for 8/8 descriptions used while building it and 4/6 held-out ones (misses: made a report where a tracker was meant; added tasks to an attendance question). All four templates ran. The report summary takes about 8 seconds and **can misstate facts**: in testing it called projects "on track" while also listing one as late. Check it against the listed items. The follow-up classifier also labelled a phishing email "needs reply"; the code check, not the model, kept it out of the suggestions.

## Designed for later, not built

| Requirement | What is ready | Still needed |
| --- | --- | --- |
| Mac mini, 24/7 | Scheduler, catch-up, notifications | Start at login; unlocking after a reboot without someone present; remote access design |
| Windows | New automation code is plain Python | Replacements for the macOS encryption call, Keychain, sandbox, notifications, Apple Calendar and `run.sh`. **Without a sandbox, MCP tools won't run unattended.** |
| One-click install | No third-party Python packages | Installers; bundling Ollama and models |
| OneDrive backup | Versioned configuration file, encrypted outputs | Backup and restore. Don't point a syncing folder at the live data directory |
| No duplicate runs across devices | Permission is tied to one computer, so copied data arrives switched off | If you turn the same automation on on two computers, both will run it |
