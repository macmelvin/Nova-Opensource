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
| Intelligence panel | Engines, AI Brain diagnostics, privacy and accounts | None | Real values: local engine, documents indexed, encryption, `external_ai: never`, `account_2: view only, no AI`, sending needs approval |
| Smart Tasks | Count cards, tabs, search, status menus, New Task, AI suggestions | Plain filtered list | All of these. Suggestions come from Smart Inbox, and nothing is saved until you press Save |

## Intentionally different
- No Claude or Auto engine switch and no simulated figures: NOVA is local only.
- "Local assistant" rather than "BCOS · Prototype": NOVA is independent.
- Kept NOVA-only screens: Today, Calendar, Email, Memory, Automations, MCP tools, WhatsApp
  (demo), Backup, Setup & updates.
- **Account 2:** a rule shown in the panel, not yet enforced in the WhatsApp demo; see
  [WHATSAPP-MCP-ASSESSMENT.md](WHATSAPP-MCP-ASSESSMENT.md). PriceWatch is not included.

## Checked
Rendered from the built app at 1440×900 with made-up data: chat, panel, Smart Tasks, Smart Inbox.
Not checked: Safari, narrow widths, VoiceOver, light theme after these changes.

Setup forms keep what you type when the screen redraws (checked in the installed app); nothing typed is stored or logged. Pure-CSS shapes are used because the page's security policy blocks inline images.
