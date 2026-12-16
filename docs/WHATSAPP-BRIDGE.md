# Real WhatsApp through a bridge (NOVA-032, Personal edition)

**Status: built and tested with a made-up bridge database and a made-up send endpoint. No real
account has been linked and no real bridge has been run by NOVA's developers.** Off until you
add an account; never available in customer builds.

## Risk (shown in NOVA before each account is added)
WhatsApp does not allow unofficial apps. Linking through the bridge can get the number
suspended, temporarily or permanently, and a suspension logs out every device on it. Use a
number you can afford to lose.

## How it works
- The Personal app contains NOVA's own copy of the bridge (`bridge/`). Add an account (risk box, passcode,
  `PAIR ACCOUNT 1` or 2), press **Connect**, and scan the QR code shown in NOVA, or type your number to get a code.
  No Terminal is needed.
- NOVA picks a free port (never 8080), restarts the bridge if it stops, and stops it when you quit.
- Each account uses its own folder under NOVA's data. NOVA only runs or stops programs in those folders; one you
  started yourself earlier is left alone until you press **Take over**.
- NOVA discards the bridge's output (it contains message text), opens its database read-only, and sends only
  after you confirm.
- **Both accounts are read from the start.** You can pause Account 2 at any time with your passcode; pausing deletes what NOVA kept for it.

## Security finding about the original bridge (checked in its source, 2025-07 commit 7d6a06d)
Its REST server listens on **every network interface** (`:8080`) with **no password**, so anyone on the same
network could send WhatsApp messages as you. NOVA's copy must be patched before use: listen on `127.0.0.1` only
and take the port from `NOVA_BRIDGE_PORT` (refusing 8080). Its `store/` database is also unencrypted; keep it
inside FileVault. Both are why NOVA only ever uses a bridge folder it created itself.

## Limits
- Not yet proven against a real account by NOVA's developers; pairing is for the owner to do.
- The bridge's `store/` database is not encrypted: keep FileVault on.
