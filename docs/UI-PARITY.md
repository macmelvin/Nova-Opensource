# UI parity with BCOS (NOVA-032 addendum)

**References used (all authorised, read only):** the frozen NOVA UI V2.0 and Smart Tasks V1
prototypes and their screenshots in `nova-workspace`. No other BCOS screenshots or
specifications were available; BCOS production and the Mac mini were not accessed, and no
BCOS or prototype source code was copied. Smart Inbox, AI Brain and Settings have no
reference screenshot, so they take the shared look only.

## Differences found, and what was done
| Area | Reference | NOVA before | Now |
|---|---|---|---|
| Default look | Dark navy | Followed the Mac (usually light) | Dark by default; Light and Match Mac stay in Settings |
| Sidebar | Chat, Smart Inbox, AI Brain, Tasks, System Health, then recent chats | 16 flat items | Those five first, then **Workspace** and **NOVA** groups holding everything else |
| Welcome cards | Daily Briefing, Outstanding Replies, My Tasks, Search Memory | Briefing, Tasks, Documents, Web | The reference four (Outstanding Replies opens Smart Inbox; Search Memory opens AI Brain). Web and documents stay as toggles under the message box |
| Orb | Orb, state text (LISTENING) in the header | Static | Header shows LISTENING or THINKING; the ring turns green while listening |
| Message box | Pill with round arrow button | Text Send button | Round gradient arrow button |
| Top bar | Engine pill, panel toggle | None | Engine pill (Local, model) and an **Intelligence panel** |
| Intelligence panel | Engines, AI Brain diagnostics, privacy and accounts | None | Real values: local engine, documents indexed, encryption, `external_ai: never`, `account_2: read, can be paused`, sending needs approval |
| Smart Tasks | Count cards, tabs, search, status menus, New Task, AI suggestions | Plain filtered list | All of these. Suggestions come from Smart Inbox, and nothing is saved until you press Save |

## Intentionally different
- No Claude or Auto engine switch and no simulated figures: NOVA is local only.
- "Local assistant" rather than "BCOS · Prototype": NOVA is independent.
- Kept NOVA-only screens: Today, Calendar, Email, Memory, Automations, MCP tools, WhatsApp
  (demo), Backup, Setup & updates.
- **Account 2:** read from the start by the owner's decision; can be paused. See
  [WHATSAPP-MCP-ASSESSMENT.md](WHATSAPP-MCP-ASSESSMENT.md). PriceWatch is not included.

## Checked
Rendered from the built app at 1440×900 with made-up data: chat, panel, Smart Tasks, Smart Inbox.
Not checked: Safari, narrow widths, VoiceOver, light theme after these changes.

Setup forms keep what you type when the screen redraws (checked in the installed app); nothing typed is stored or logged. Pure-CSS shapes are used because the page's security policy blocks inline images.

## Final reference (WhatsApp Control Centre = primary, Production Dashboard = secondary)
- **Dashboard** is the first item in the sidebar (Chat stays the screen NOVA opens on). It reads `/api/dashboard`,
  which is built from NOVA's real state each time: account/bridge/device counts, whether a local bridge port is
  actually listening, Qwen readiness, security switches (passcode, encryption, FileVault, recovery key, last backup,
  remote access, signed updates) and every service from System Health.
- Layout follows the references: status cards, connected devices, quick actions, WhatsApp accounts, security & control,
  system health, "AI second brain", what NOVA can do, restrictions. Secondary reference: restrictions list, risk-style
  status chips and the honest "not production-ready" line.
- **Shown as not built, never as working:** notifications for new WhatsApp messages and Quick Reply from a notification
  (the Pause Notifications button is disabled with the reason). Notification Modes (Full/Private/Off), a roadmap panel
  and the production-host/DR items are BCOS operations, not NOVA features, so they are not drawn.
- **DORA / JARVIS:** assessed, not built as modes. DORA (business) maps to Smart Inbox, Tasks, Automation Studio and
  trackers; JARVIS (personal) maps to Chat, Today, Calendar, Email and memory. Both show "partial", no new backend.
  A real mode switch would only change the system prompt and which screen opens; recommended later, not needed now.
- Account 2 appears as "Read by NOVA (you can pause it)". Customer edition shows WhatsApp as off.
