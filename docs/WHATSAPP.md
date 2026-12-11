# NOVA-009: WhatsApp read and reply, 2026-12-11

**Status: works with made-up messages only. No real number is connected.** No connector found
meets the licensing, terms, security and isolation requirements.

## Connector options
| Option | Cost and licence | Why not |
|---|---|---|
| [whatsmeow](https://github.com/tulir/whatsmeow) (Go) | Free, MPL-2.0 | Unofficial client |
| [Baileys](https://github.com/WhiskeySockets/Baileys) (Node) | Free, MIT | Unofficial client |
| [whatsapp-web.js](https://github.com/pedroslopez/whatsapp-web.js) | Free, Apache-2.0; needs a headless browser | Unofficial client |
| [WhatsApp Business Platform, coexistence](https://developers.facebook.com/docs/whatsapp/embedded-signup/custom-flows/onboarding-business-app-users) | Official. [Pricing](https://developers.facebook.com/docs/whatsapp/pricing): some replies free, others charged | See below |

**Unofficial clients.** WhatsApp says linking an account to an unofficial app
[violates its Terms](https://faq.whatsapp.com/1217634902127718) and can lead to a temporary or
permanent ban, including losing the ability to link devices. The
[Terms](https://www.whatsapp.com/legal/terms-of-service) let it suspend access.

**Official route.** Needs a WhatsApp *Business app* number; you must be a Meta Solution
Partner or Tech Provider (or go through one); messages arrive by webhook, so something has to
be reachable from the internet; group chats are not synced.

**Effect on BCOS.** An account allows [up to four linked devices](https://faq.whatsapp.com/378279804439436),
so adding one need not log BCOS out. The danger is the account: a ban or linking restriction
on a number would take BCOS's session with it. BCOS and the Mac mini were not accessed, so how
BCOS connects was not checked.

## What works (demo data, two accounts)
- Each account shows its name and number, its conversations, senders and times.
- You tick which conversations NOVA may read. Others are never read, stored or shown to Qwen.
  Unticking deletes the stored copy.
- Search; summarise unread; summarise a conversation. English, Chinese and mixed.
- Suggest a reply (optionally say what you want to say), edit, regenerate, discard.
- **Review and send** shows the account, recipient and exact words. Then you press Send.

## Setting up
```bash
python3 -m nova.auth
```
Sets the passcode (at least 8 characters). WhatsApp stays unavailable until you do. NOVA then
asks for it for everything. **If you forget it, the WhatsApp data cannot be recovered.**

## Safeguards (all in code)
| Rule | How |
|---|---|
| Send only after you confirm | A one-time approval, valid 5 minutes, for one account, recipient and exact text |
| Edits cancel approval | Any change, including changing it back |
| No wrong account | The draft, conversation and account must all match |
| No duplicates | Recorded before sending; double presses send once; the same text to the same chat is blocked for 10 minutes |
| Unclear outcomes | Marked "unknown" and never resent, including after a crash |
| No bulk or automatic sending | No such code; at most 5 a minute |
| Messages can't act | Reading them never sends, searches, saves a memory or makes a task |
| Planted instructions | Cut out before Qwen sees them, and flagged to you |

Qwen is given only the conversation, never your memories or documents.

## Sign-in and encryption
- Passcode: PBKDF2-SHA256, 600,000 rounds; wrong guesses are slowed down.
- Sessions: HttpOnly, SameSite=Strict cookie; ends after 8 idle hours, on Lock, or restart.
- WhatsApp data: AES-256 (macOS CommonCrypto) with HMAC-SHA256, one file and key per account
  in `data/whatsapp/`. The master key is stored only locked by your passcode.
- **Existing chats, memories, tasks and document index are still unencrypted.** The passcode
  guards them in the browser, not on disk. Nothing was migrated; that needs your approval.

## Test results
- Unit and server: 155 pass (28 new): encryption, sign-in, account isolation, approval,
  duplicates, failures, hostile messages.
- Live with `qwen3.5:4b`: 13/14 (`e2e-whatsapp-results.txt`). The miss: a draft promised
  "by early morning today", which nobody had said. The first run (`e2e-whatsapp-first-run.txt`)
  passed lenient checks but reversed who would book a restaurant and played along with a
  scammer; the instructions were fixed and the checks tightened.
- Browser: lock, sign in, allow, draft, edit, confirm, send, search, summary, lock.
- Regressions: chat 11/11, tasks 22/22, memory 20/20, voice 12/12, AI Brain 27/27, web 16/17
  (the checker did not recognise a correct "none of the results say" answer), planted
  instructions 0/66.

## Resources
Median reply 1.4–2.0 s, summaries 2–6 s, search under 2 ms, about 24 MB for the WhatsApp
service. No new models or dependencies.

## Limitations
- No real WhatsApp. Text only: no photos, voice notes or files.
- **Read every draft.** The 4B model can invent promises or get dates wrong in summaries.
- The instruction filter can be beaten by new wording, and can hide an innocent sentence from Qwen.
- While NOVA is locked nothing can be read, so a future connector could not sync then.

## Adding a real connector
Implement the four methods of `Connector` in `nova/whatsapp.py` (accounts, chats, messages,
send). `send` must raise `NotSent` only when certain nothing went. Pairing a real number or
sending a real message needs the owner's explicit approval first.
