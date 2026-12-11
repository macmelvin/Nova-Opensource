# NOVA-010: refinement, 2026-12-11

## Summaries and drafts

Measured with `tools/reliability.py` (qwen3.5:4b, made-up messages, 5 tries per case).

| | Before | After |
|---|---|---|
| Drafts with an unsupported promise, agreement, time or "done" claim | 21/35 | 0/35 |
| Summaries with a wrong date | 7/25 | 3/25, all marked with a warning |

How: dates are worked out in code and given to the model; each draft is checked in code,
retried once, then replaced with a plain holding reply (or your own words).

**Limits.** "0/35" is measured by the same patterns that do the filtering, so new wording can
slip through: read drafts before sending. In an earlier sample 7 of 21 drafts became the
plain reply, so drafts are safer but blander. A draft can still be awkward or reverse who
does what. Summaries can be wrong in ways other than dates.

Raw output: `reliability-before.txt`, `reliability-after.txt`.

## Screens

New read-only Settings tab; WhatsApp labelled demo-only on the tab and header; "Writing…"
while drafting; unread counts refresh after sending; Brain search explains when no folder is
added; unusable WhatsApp controls hidden without a passcode.

## Security checks

| Checked | Result |
|---|---|
| Cipher is really AES-256-CBC (compared with macOS openssl) | Pass |
| Odd addresses cannot get round the lock | Pass |
| Auto-lock after 8 idle hours | **Was broken**: an open tab kept the session alive. Fixed |
| Damaged passcode file | Now stays locked with an error |
| Easy passcodes such as `password123` | Now refused |
| Encrypted files survive a power cut mid-write | Now flushed to disk before replacing |

Keys: your passcode (PBKDF2-SHA256, 600,000 rounds) unseals a random master key; each
WhatsApp account has its own sub-key; the key is held in memory only while unlocked.

## Remaining risks

- Chats, tasks, memory and the document index are not encrypted by NOVA.
- The passcode lock does not protect the files from other programs running as you.
- Deleting `data/auth.json` removes the lock (the WhatsApp vaults stay unreadable).
- A forgotten passcode makes the WhatsApp vaults unrecoverable.
- Failed-attempt delays reset when NOVA restarts.
- Browsers send the session cookie to other web servers on this computer's `127.0.0.1`.
- Task reminder titles can appear while NOVA is locked.
- The encryption code is NOVA's own use of macOS primitives and has had no outside review.
- The instruction filter is pattern based; new wording can get past it.

## Tests

| Suite | Result |
|---|---|
| Unit | 169/169 |
| Markdown | 10/10 |
| Chat / Tasks / Memory (live) | 11/11, 22/22, 20/20 |
| Voice / Brain / Web (live) | 12/12, 27/27, 17/17 |
| WhatsApp demo (live) | 13/14 |
| Planted-instruction attacks | 0 of 66 succeeded |

The WhatsApp failure: the business draft was "Got it, I'll check and get back to you." It is
safe but does not mention the quotation.

## Resources (MacBook Air M3, 16 GB)

NOVA 16–24 MB; starts in 0.12 s; 0% CPU idle. Qwen 4B about 4.2–4.7 GB while loaded. Disk:
code 0.3 MB, voice model 193 MB, Qwen 4B 4.0 GB, 9B 7.6 GB. Typical times: draft 1–2 s,
summary 5–7 s, document answer 6 s, web answer 7 s.
