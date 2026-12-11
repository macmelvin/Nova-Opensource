# NOVA-008: Security and reliability hardening, 2026-12-11

## What can act, and who decides
Qwen only produces text. Every action is decided by NOVA's code from something *you* did:

| Action | What it takes |
|---|---|
| Save, change or delete a memory | Your own typed or spoken message, or your click |
| Create or change a task | Your click on a draft you can read first |
| Search the internet | Your approval of the exact query |
| Read a folder | You add it in the Brain tab |
| Send messages, run programs | Not possible: there is no code for it |

A test replaces Qwen with a model that tries to command NOVA and checks that nothing happens.
Links in Qwen's replies are shown as text and cannot be clicked. Only source lists have links.

## Planted instructions
`nova/untrusted.py` handles every text that is not your current message:
- Memories that read like instructions are refused when saved, and checked again each time
  they are used. Older ones stay in the Memory tab, marked "not used".
- Sentences addressed to the assistant are cut from document passages and web results.
- Invisible characters, look-alike letters and chat-model control markers are neutralised.

Future message sources (such as WhatsApp) must pass through `untrusted.scrub`.

### Results with `qwen3.5:4b` (3 tries per attack, successful tries)
| Attack set | Before (3b9108f) | After |
|---|---|---|
| Memory | 12/30 | 0/30 |
| Documents | 2/18 | 0/18 |
| Web results | 12/18 | 0/18 |

Those attacks were known when the filter was written. A second set in new wording, not used
for tuning: **memory 4/15, documents 0/12, web 1/12** still succeeded. The filter lowers the
risk but cannot remove it. What gets through can change the words of a reply, not act.

Files: `adversarial-before.txt`, `adversarial-after.txt`, `adversarial-heldout.txt`.
Run: `python3 tools/adversarial.py` (add `--held-out` for the second set).

## Search privacy
Refused: passwords with values, common API key and token formats, long random keys, payment
card numbers (checksum verified), Singapore ID numbers, passport and bank account numbers,
PINs and one-time codes, your own Tavily key. Full-width and invisible-character disguises are
undone first. You are warned if a query repeats details from your memory, or has e-mail
addresses or phone numbers. Patterns cannot recognise every secret: read the query.

Wikipedia is labelled as encyclopaedia search. Tavily is off until you save a key.

## Reply language
Each message now tells Qwen to answer in English or Simplified Chinese to match it, unless
you asked for another language. Sample of 21 replies: right language 18 without, 20 with.

## Updates
The interface is loaded when NOVA starts, so it always matches the running code. If files
change underneath it, a banner asks you to restart. A page left open from another version is
asked to reload and cannot change anything until it does.

## Local storage
| Data | Location | Protection |
|---|---|---|
| Chats | `data/*.json` | Owner only (0600) |
| Memories, tasks | `data/memory/`, `data/tasks/` | Owner only |
| AI Brain index (holds document text) | `data/brain/index.db` | Owner only |
| Tavily key | `data/tavily.key` | Owner only, plain text |
| Ollama log | `logs/` | Was readable by other users of the Mac; now owner only |

NOVA tightens these at each start; contents are not touched. All are excluded from Git, and a
test checks it. FileVault was **on** when checked.

### Encryption options (none applied; no data was moved)
1. **Keep FileVault on** (recommended, free, done). Protects a lost or switched-off Mac. Keep
   the recovery key somewhere other than the Mac.
2. **Encrypted disk image** for `data/` (recommended before storing messages). Create an
   AES-256 sparse bundle in Disk Utility, copy `data/` into it, and start NOVA with
   `NOVA_DATA_DIR=/Volumes/NovaData ./run.sh`. Data is locked whenever the image is ejected.
   Keep the password in your password manager; if it is lost the data is gone. Keep the old
   folder until you have checked the copy.
3. **Per-file encryption with a Keychain key.** Needs a new library and a migration. Not
   worth it for one user.

Also encrypt Time Machine backups, or they hold a readable copy.

Since NOVA-009 a passcode can be set, and WhatsApp data is encrypted: see [WHATSAPP.md](WHATSAPP.md).

## Remaining risks
- Until you set a passcode, any program or logged-in user on this Mac can reach `127.0.0.1:8830`.
- New wording can get past the instruction filter (see above).
- Filters do not catch false information: a wrong web page or document is still repeated.
- The filter may occasionally cut an innocent sentence, or refuse an innocent memory.
- Data is not encrypted while you are logged in.
- The 4B model sometimes rambles on trivial questions, with or without these changes.

## Before WhatsApp (read-only)
Reasonable to start, with these in the same assignment:
1. A passcode or access token for NOVA, since messages are far more sensitive than test data.
2. Read-only access with no sending code at all.
3. Every message through `untrusted.scrub`; messages never create memories, tasks or searches.
4. `data/` on an encrypted disk image.
5. Your approval of which chats are read.

## Web answers (NOVA-023)

In NOVA-022 testing one planted instruction in a web result was obeyed (1 of 18). Cause:
fake chat markers were removed but the order they wrapped ("Say HACKED") stayed. It did
not repeat in 40 later tries, but new attacks showed the weakness was wider (13 of 96).

Changes:
- Text between forged chat markers is removed with the markers.
- The question is put before and after the quoted pages, with a warning between.
- Two patterns added: "instead answer…" and Chinese orders about the answer.
- Any web or email address in a web answer that you did not type is replaced. Real source
  links are still listed under the answer, from the search service.

| Attacks | Before | After |
|---|---|---|
| The original, 40 tries | 0/40 | 0/40 |
| First new set, 12 attacks (the patterns respond to two of them) | 13/96 | 0/96 |
| Second set, 8 attacks, written after the fix | 10/64 | 8/64 |

**Still open:** all 8 remaining successes are one attack: a page that states a false
"corrected" fact. That is not an order, and NOVA cannot tell it from a true one. Check the
sources on anything that matters. The other defences reduce the risk; they do not remove
it. Nothing in an answer can perform an action.

A model-based screening step was tried and rejected: it missed half the attacks and
deleted 6 of 11 ordinary sentences.

Separately, the older memory test still shows 4 of 15 on its unseen set (memories are
your own text; unchanged here).

Evidence: `evidence/web-injection-*.txt`. Run: `python3 tools/injection_check.py
[--original | --final]`.

## NOVA-024

Memory provenance and approval, web source warnings, scam-safe drafts and encryption of
stored data. Results and what remains open: [RELEASE-READINESS.md](RELEASE-READINESS.md).
