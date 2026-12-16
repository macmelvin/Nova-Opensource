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
| AI Brain: search your documents | Partial | Workspaces, Office files, notes, with sources. Keyword search, not meaning. Not yet used on your real folders |
| Web search with citations | Partial | Wikipedia unless a free Tavily key is added |
| Voice: hold to talk, spoken replies | Partial | Needs `tools/setup_voice.sh`; no interruption mid-reply, no wake word; Chinese–English mixing not accepted |
| WhatsApp read, search, summarise, draft, send | Demo | No real number. Sending reaches nothing |
| Smart Inbox / Outstanding Replies | Partial | [Smart Inbox](INBOX.md) built; WhatsApp in it is demo only |
| Daily briefing | Partial | Tasks, calendar and important email (demo until connected); no messages |
| Calendar | Partial | Built in NOVA-013; demo data until the owner connects Apple Calendar |
| Email | Partial | Built in NOVA-013; demo data until the owner connects an account |
| System Health Dashboard | Done (NOVA-018) | About NOVA and this computer only; no BCOS connection. See [HEALTH.md](HEALTH.md) |
| Settings screen | Working | New. Read-only |
| Passcode lock | Working | Optional; off until you set one |
| Encryption at rest | Partial | WhatsApp vaults by NOVA; everything else relies on FileVault |
| Approve-before-acting | Working | WhatsApp send and web search; enforced in code |
| Client separation | Missing | |
| NOVA UI V2.0 design | Working | Integrated in NOVA-012; [differences](UI-V2.md) |
| What BCOS does in production today | Unverified | Not accessed |

## WhatsApp: both accounts are read (owner decision, 2026-12-16)

The original specification said Account 2 is never read. The owner decided otherwise: both
accounts are read from the start. Account 2 can be paused at any time with the passcode;
pausing deletes what NOVA kept for it, and a paused account is never read, stored, summarised
or sent from. Groups are still excluded from the bridge's default, and WhatsApp goes only through
the NOVA bridge.

## Roadmap (revised 2026-12-11)

| Assignment | Scope |
|---|---|
| NOVA-012 | UI V2.0 integration |
| NOVA-013 | Calendar and email integration (built, tested on demo data; no real account connected yet) |
| NOVA-014 | MCP integration layer (built; [details](MCP.md)) |
| NOVA-015 | Automation Studio (built; [details](AUTOMATION.md)) |
| NOVA-016 | Smart Inbox (done) |
| NOVA-017 | AI Brain expansion (done) |
| NOVA-018 | System Health Dashboard (done) |
| NOVA-019 | Multiple devices and secure remote access (done; remote access off until the owner enables it) |
| NOVA-020 | Encrypted backup and recovery, to a local or OneDrive folder (done; tested with made-up data only, not on Windows) |
| NOVA-021 | One codebase for macOS and Windows (done on macOS; Windows written but not tested on Windows) |
| NOVA-022 | Mac app and DMG, setup screen, data copy, signed updates (done; not notarised; Windows installer configuration untested) |
| NOVA-023 | Mac mini hosting readiness: background service, host check, web-injection fix (simulated only; not verified on a Mac mini) |
| NOVA-024 | Release readiness: approved-only memory, web cautions, scam-safe drafts, encrypted data; not production ready ([report](RELEASE-READINESS.md)) |
| NOVA-025–027 | Customer edition, signed in-app updates with backup and rollback, guided setup ([CUSTOMER.md](CUSTOMER.md)) |
| NOVA-028–030 | Deterministic drafting checks, web disagreement notes, Windows installer config, licence/privacy/support documents, distribution test |
| NOVA-031 | Final acceptance: restore stays encrypted, owner release command, [checklist](ACCEPTANCE.md) |
| NOVA-032 | Form-state fix; [BCOS UI parity](UI-PARITY.md); [WhatsApp bridge connector](WHATSAPP-BRIDGE.md) (untested against a real bridge); email and calendar set up in the app; microphone fix (speech model download, clearer errors); [WhatsApp MCP assessment](WHATSAPP-MCP-ASSESSMENT.md) |

Security and release readiness is not yet scheduled.

Live WhatsApp stays deferred until there is a suitable connector and the owner approves it
(the account rule above must be settled first).

**Permanent scope decision:** PriceWatch is excluded from NOVA-OPENSOURCE. It is not part of
the roadmap, the parity requirements or the release criteria. BCOS and its own PriceWatch
features are unaffected.
