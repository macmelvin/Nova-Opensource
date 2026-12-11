# Real WhatsApp through a bridge (NOVA-032, Personal edition)

**Status: built and tested with a made-up bridge database and a made-up send endpoint. No real
account has been linked and no real bridge has been run by NOVA's developers.** Off until you
add an account; never available in customer builds.

## Risk (shown in NOVA before each account is added)
WhatsApp does not allow unofficial apps. Linking through the bridge can get the number
suspended, temporarily or permanently, and a suspension logs out every device on it. Use a
number you can afford to lose.

## What NOVA does and doesn't do
- NOVA **does not pair or run the bridge.** You do, and you scan the QR code yourself.
- Each account has its own bridge folder under NOVA's data (`whatsapp-bridges/account_1`,
  `account_2`) shown in the WhatsApp screen. NOVA never uses any other bridge or folder, so an
  existing installation, including BCOS's, can't be picked up by mistake. Port 8080, the bridge's
  default, is refused for the same reason.
- Adding an account needs the risk box ticked, your passcode again, and typing `PAIR ACCOUNT 1`
  (or 2) exactly. Each account is separate.
- NOVA opens the bridge's database **read-only** and reads only conversations you tick. Replies
  are drafted by Qwen and sent only after you confirm the exact text (the existing approval flow).
  A bridge that is not running means "not sent"; an unclear result is never resent.
- **Account 2 stays restricted** (view only, no AI): NOVA does not open its database, list
  its chats, store anything for it, summarise it or send from it. The rule is in code and tested.

## Security finding about the original bridge (checked in its source, 2025-07 commit 7d6a06d)
Its REST server listens on **every network interface** (`:8080`) with **no password**, so anyone on the same
network could send WhatsApp messages as you. NOVA's copy must be patched before use: listen on `127.0.0.1` only
and take the port from `NOVA_BRIDGE_PORT` (refusing 8080). Its `store/` database is also unencrypted; keep it
inside FileVault. Both are why NOVA only ever uses a bridge folder it created itself.

## Setting up a bridge (unverified here; check the project's own README)
1. Get https://github.com/lharries/whatsapp-mcp (MIT) and build `whatsapp-bridge` with Go.
2. In its `main.go`, change the port from 8080 to a free one (for example 18081 and 18082).
3. Run it from the folder NOVA shows for that account, so its `store/` lands there. Scan the QR
   code in WhatsApp › Linked devices.
4. In NOVA: WhatsApp › Real WhatsApp accounts › add the account with the same port.

## Not built
- **Notifications for new WhatsApp messages.** Smart Inbox shows them when you refresh.
- Photos, voice notes, files; unread counts (the bridge doesn't keep them).
- Anything is untested against a real bridge: summaries, Smart Inbox, trackers and automations
  use the same connector, so should work, but that is unproven. The database layout is from the
  bridge's public design and may differ in your version.
