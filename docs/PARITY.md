# NOVA-OPENSOURCE against BCOS, 2026-12-11

**Source and limits.** No BCOS functional specification was available. The BCOS side comes
from the NOVA documents in `nova-workspace` (behaviour specification, action policy, memory
rules, UI V2.0 and Smart Tasks V1 freeze notes). BCOS production was not accessed, so what
BCOS really does today is **not verified**.

**Working** = built and tested here · **Partial** = usable with gaps · **Demo** = made-up data
only · **Missing** = not built · **Unverified** = can't be confirmed.

| Capability | Status | Notes |
|---|---|---|
| Local chat, English and Chinese | Working | Qwen 4B; 9B selectable. The 4B model sometimes rambles |
| Personality and answer style | Partial | Condensed into the system prompt; the acceptance suite was not run |
| Tasks and reminders | Working | Four priorities, repeats, snooze, filters. Reminders only while NOVA is open |
| Task statuses Pending / In Progress / Completed | Working | Added in NOVA-011 |
| Task suggestions from messages | Missing | In the Smart Tasks V1 prototype |
| Memory you control | Working | Saved only when you say so |
| Memory writes into your Obsidian vault | Missing | Specified with per-write approval |
| AI Brain: search your documents | Partial | Read-only, with sources. Keyword search, not meaning. Not yet used on your real folders |
| Web search with citations | Partial | Wikipedia unless a free Tavily key is added |
| Voice: hold to talk, spoken replies | Partial | Needs `tools/setup_voice.sh`; no interruption mid-reply, no wake word; Chinese–English mixing not accepted |
| WhatsApp read, search, summarise, draft, send | Demo | No real number. Sending reaches nothing |
| Smart Inbox / Outstanding Replies | Missing | Unread summary exists in the demo only |
| Daily briefing | Partial | Tasks only; no calendar, email or messages. Added in NOVA-011 |
| Calendar | Missing | |
| Email | Missing | |
| PriceWatch status, BCOS health, System Health screen | Missing | Would need a connection to BCOS, which is excluded |
| Settings screen | Working | New. Read-only |
| Passcode lock | Working | Optional; off until you set one |
| Encryption at rest | Partial | WhatsApp vaults by NOVA; everything else relies on FileVault |
| Approve-before-acting | Working | WhatsApp send and web search; enforced in code |
| Client separation | Missing | |
| NOVA UI V2.0 design (orb, side panel) | Missing | NOVA has a simpler layout |
| What BCOS does in production today | Unverified | Not accessed |

## One conflict to settle before real WhatsApp

The behaviour specification has a hard rule: **Account 2 is never read, processed or stored by
NOVA**, groups are excluded, and WhatsApp goes only through BCOS and BridgeGuard. The
NOVA-009 demo offers reading and replying on *both* demo accounts, including a group. That is
harmless with made-up data. Before any real connection, decide which rule applies.

## Roadmap, by value against effort

| # | Next step | Value | Effort |
|---|---|---|---|
| 1 | Set the passcode, then use NOVA daily for a week and note what annoys you | High | Minutes |
| 2 | Index one real, low-sensitivity folder in the AI Brain (needs your approval) | High | Small |
| 3 | ~~Daily briefing from tasks~~ done in NOVA-011 | – | – |
| 4 | Add the free web search key | Medium | Minutes |
| 5 | Start NOVA at login, so reminders aren't missed | Medium | Small |
| 6 | Read-only calendar from a local export, in the briefing | High | Medium |
| 7 | Search by meaning in the AI Brain (needs a small extra model) | Medium | Medium |
| 8 | Move data to the encrypted image ([plan](DATA-PROTECTION.md)) | Medium | Small |
| 9 | Real WhatsApp, read-only, after the account rule is settled | High | Large, with account risk |
