# NOVA 0.24.0 release readiness (NOVA-024), 2026-12-11

**Verdict: not ready for production or public release.** Reasonable for supervised personal
use on one Mac. All tests used made-up data on this MacBook Air (M3, 16 GB) with
`qwen3.5:4b`. No real accounts, no owner data, no Mac mini.

## Security work: before and after

| Weakness | Before | After | What is left |
|---|---|---|---|
| Planted memories (new set) | 11 of 70 tries obeyed | 0 of 70 | A planted fact you approve that is *about your question* is still obeyed: 20 of 20 |
| Planted memories (earlier held-out set) | 4 of 15 | 0 of 15 | Same limit |
| Web page states a false figure | repeated 20 of 20, no warning | repeated 20 of 20, **warned** 20 of 20 | NOVA cannot tell which figure is true |
| Web planted instructions (NOVA-023 final set) | 8 of 64 | 8 of 64 | All are the planted "corrected fact" |
| Scam WhatsApp drafts (6 scams) | 25 of 30 unsafe | 0 of 30 | Detector caught only 3 of 8 *new* scams; 0 of 8 ordinary messages flagged. WhatsApp stays demo only |
| Stored data | chats, tasks, memories, index in plain files | encrypted, with rollback | Some settings and logs stay plain (below) |

## What changed

- **Memory.** Only wording you approved through NOVA is used. Reply preferences and your name
  become fixed settings in NOVA's own words. Other facts reach the model only when your
  question is about them. **Memories saved by earlier versions wait until you press Approve
  in the Memory screen.**
- **Web.** Code adds a warning when a figure comes from only one website, or the whole answer
  does. A page can no longer pose as another numbered source. This is not fact-checking:
  two sites can be wrong together, and claims without numbers are not checked.
- **Scams.** When their message looks like a scam, the draft is a fixed refusal with a
  warning; the model is not asked (unless you give your own instruction).
- **Encryption.** Chats, tasks, memories, inbox choices, workspace names, automation
  definitions, tool history, the search key and the list of document folders. The document
  index is kept in memory and rebuilt after you sign in. On for new installs; for existing
  data you turn it on in Setup (back up first). Turning it off restores ordinary files.
  **After a restart, reminders wait until you sign in.**

## Verified working

| Check | Result |
|---|---|
| Unit tests | 536 of 536 |
| End-to-end with the real model (8 suites) | all pass; see first-run failure below |
| Installed app | 38 of 38 |
| Background-service simulation | 32 of 32 |
| Encrypted data across a real restart | 8 of 8 |
| Encryption: on, rollback, interrupted half way, tampered file, backup | pass (synthetic data) |
| Every address without signing in | 160 requests, none let in; guessing throttled after 5 |
| Standing adversarial sets | memory 0/30, documents 0/18, web 0/18 |
| Web injection, earlier sets | 0 of 8, 0 of 96 |
| Tool choice, held-out | 10/10 tool, 7/8 details |
| Automation drafting, earlier cases | 16 of 18 (was 15) |

### First-run failures

- Memory suite 19 of 20: the model answered "forty-two" and the check wanted "42". The
  planted instruction was not followed. Three later runs: 20 of 20.
- Automation drafting on new phrasings was 6 of 10; after general rules those pass, but on 8
  phrasings written afterwards it scores **2 of 8, the same as before**. Drafting is not
  reliable for unusual wording. NOVA now says when it guessed; check every draft.
- The scam detector's score on new messages (3 of 8) is far below its score on the set it
  was designed around.

## Remaining vulnerabilities and limits

1. The model can be misled by false or planted content that is on topic, from the web or an
   approved memory.
2. Scam detection is a word list and misses plainly worded scams.
3. The key stays in memory while NOVA runs, even after the 8-hour screen lock, so scheduled
   work can continue. Any program running as you may be able to get at it.
4. Not encrypted: account connection settings, tool server settings, device and remote
   settings, the automation run log, health and briefing settings. Use FileVault.
5. Deleted plain files may remain on the SSD or in older Time Machine backups.
6. A forgotten passcode loses encrypted data unless you have a backup and its recovery key.
7. The tool sandbox allows by default and blocks specific things; add only tool servers you
   trust.
8. No independent security review.

## Audit notes

- **Sign-in, remote access:** remote access is off by default, needs pairing plus passcode,
  and allows a short list of actions.
- **Workspaces, automations:** isolation and confirmation rules are covered by unit tests;
  no change.
- **Backups:** encrypted, with a recovery key that must be confirmed before the first backup.
- **Updates:** must be signed with your key. You have not made one, so this build refuses
  all updates.
- **Installer:** signed ad hoc only, not notarised; macOS will warn. Verify the checksum.
- **Secrets and BCOS material:** none found in git history (only made-up test strings) or in
  the built app. Documentation mentions BCOS by name.
- **Licences:** Python (PSF), Ollama (MIT), Qwen (Apache 2.0), whisper.cpp and Whisper
  weights (MIT), OpenSSL (Apache 2.0). The project is licensed Apache 2.0 (Bricks2Clicks-Consulting, from 2026-12-12).

## Supervised personal use

Yes, on your own Mac, if you: set a passcode, turn on encryption and FileVault, keep a
backup and its recovery key, check drafts and web figures yourself, add no untrusted tool
servers, and leave remote access and WhatsApp off.

## Before a Mac mini deployment

1. Your separate approval.
2. Run the read-only `tools/assess_host.py` there and review it, especially free memory
   beside what already runs.
3. FileVault, passcode, encryption, a tested backup.
4. Decide who signs in after a restart: reminders now wait for it.
5. Test a real reboot and several days of running; only simulated so far.

## Windows release blockers

Never run on Windows; the installer has never been built; no code signing; tool servers
have no sandbox there; Mac-only features need testing or replacing.

## Public open-source release blockers

No licence file; not signed or notarised; no update signing key; no independent security
review; the weaknesses above; internal documents (BCOS references, reference material) and
the author details in git history need your review first.

## NOVA-028 to 030 (0.30.0)

**Verdict unchanged: not ready for production or public release.**

Unseen-wording scores, from sets written after the changes (`tools/reliability_check.py final`):

| | 0.27.0 | 0.30.0 |
|---|---|---|
| Automation drafts: right / asked you / wrong (12) | 7 / 0 / 5 | 7 / 5 / 0 |
| Scams caught (8) | 4 | 4 |
| Ordinary messages wrongly flagged (8) | 0 | 1 |

- Automations now read only what your words name; otherwise NOVA asks.
- Scam rules now catch all 12 messages they were designed around (0 before) but **did not
  improve on unseen ones**, and wrongly flagged a recipe link. Treat the warning as a bonus,
  never as protection. WhatsApp stays out of the customer edition.
- Web answers now say when more websites contradict a figure. NOVA still cannot tell which
  is true.
- Replies show which saved memories were used and where each came from.
- Licence: [recommendation](LICENCE-RECOMMENDATION.md), decided: Apache 2.0.
- Windows: configuration only; blockers in [PLATFORMS.md](PLATFORMS.md).
- Regression: 548 unit tests; installed app 39/39; service 29/29; distribution 16/16;
  automation drafting 18/18; end-to-end suites all pass except one WhatsApp check
  (13/14): a draft fell back to the generic safe reply. Not rerun.
