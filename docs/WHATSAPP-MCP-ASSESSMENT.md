# Assessment: lharries/whatsapp-mcp for NOVA (NOVA-032)

**Update (owner authorised the connector for Personal edition): built, see [WHATSAPP-BRIDGE.md](WHATSAPP-BRIDGE.md).** The assessment below is the original desk review.

**Desk assessment only.** Neither existing installation was opened, run or read; no live
account, session file or message was touched. Based on the project's public design.

## What it is
A Go bridge (built on whatsmeow, MPL-2.0) that links to an account like WhatsApp Web, keeps
messages in a local SQLite file and listens on a local HTTP port; plus a Python MCP server
that reads that file and asks the bridge to send. MIT licence.

## Fit with NOVA
| Question | Finding |
|---|---|
| Can NOVA use it? | Yes, in principle: a `Connector` (accounts, chats, messages, send) that reads the bridge's database and sends through its port. About a day of work. |
| Encryption | **Conflict.** The bridge keeps messages and its session unencrypted on disk. NOVA's rule is encrypted storage. It needs its own folder on an encrypted volume, and NOVA must hold only the chats you tick. |
| Local port | The bridge's sending port has no sign-in: any program on the Mac could send as you. Needs a firewall rule or a wrapper that NOVA alone can call. |
| Account risk | Unofficial client. WhatsApp's terms prohibit it; a ban of a number can end all its linked devices. Not caused by NOVA's code, but real. |
| Prompt injection | Incoming messages are untrusted. NOVA already strips planted instructions and never sends without your approval, but MCP tools exposed straight to an AI (as in the original) would skip those protections. Use only through NOVA's connector. |
| Two installations | Keep them separate. Each becomes its own NOVA account with its own encrypted file and key. **Account 2 rule (correction):** the behaviour specification says Account 2 is never read, processed or stored by NOVA (view only, no AI), and groups are excluded. The demo does not enforce that yet. Before any real pairing it must be enforced in code (a per-account "no AI" flag), with a test, and the pairing must go through that rule. The Intelligence panel shows this rule. |
| BCOS | Do not reuse any BCOS session or bridge. A new link on a spare number, or a copy of the bridge with its own store, keeps BCOS out of the blast radius. |
| Customer edition | Stays off: no WhatsApp in customer builds. Personal edition only. |

## Recommended path (needs your separate approval for each step)
1. Choose the number to link first (a spare one is safest) and accept the ban risk.
2. NOVA starts a fresh bridge in its own folder; you scan one QR code.
3. Read only, one tick-listed chat, a few days. Then decide on sending.

## Not done
No pairing, no messages read, no bridge started. Ask for step 1 when you're ready.
