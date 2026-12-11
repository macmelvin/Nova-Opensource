# NOVA-004: Persistent memory and personality, 2026-12-11

## Using it
| Say | What happens |
|---|---|
| `Remember that…` / `记住…` | Saved, with Undo. If it conflicts with an existing memory you choose Replace or Keep both |
| `What do you remember (about…)?` / `你记得什么？` | Lists stored entries (read from storage, not generated) |
| `Update memory: …` / `更正记忆：…` | Choose which entry to replace |
| `Forget…` / `忘记…` | Choose which entry to delete |

A personal statement such as "I live in Tampines" brings up **Remember this?** Nothing is saved
unless you click Remember. The Memory tab views, adds, edits, deletes, switches individual
entries or all memory off, and marks entries "Always use".

## Privacy safeguards
- Stored only in `data/memory/memory.json` (folder 0700, file 0600, ignored by Git). Not encrypted.
- Passwords, keys, tokens, NRIC/FIN, card and account numbers are refused, including on edit.
- Health, religion, politics, salary and similar are never suggested; saved only if you ask.
- Replaced or deleted text is removed from the memory file. It can still appear in saved chat
  history: delete those chats too if needed.

## Why a memory cannot take control
- Commands are read only from your own message, never from model replies or stored memories.
- NOVA has no ability to act from chat; tasks are saved only through the form.
- Obvious instructions are refused at save time (a pattern filter; rewording can evade it).
- Memories reach the model as quoted facts, followed by an order not to obey them. A planted
  instruction that passed the filter was ignored in the live test; this is not a guarantee.

## Retrieval and context
- At most 5 memories (600 characters) per message: "Always use" ones plus those sharing words
  or a common idea (name, home, work, drink, food…) with the message, English or Chinese.
- Of two memories about the same thing, only the newest is sent.
- History is trimmed by estimated tokens (about 6,400), and the chat now says when older
  messages are left out. Replies cut at the length limit are labelled. Messages too long to be
  read in full are refused.

## Reuse from N1 (design documents only, no code)
Reused: personality (direct, concise, warm, British spelling, honest about uncertainty,
challenge once, calm with bad news), approval before learning, never store credentials,
retrieve only what is needed, preferences cannot relax safety. Left out: AI Brain vault,
WhatsApp/BCOS rules, owner-specific names, "never delete" (here Forget really deletes),
voice. Humour was dropped after the 4B model overdid it.

## Test results
- Unit/server: 59 pass. Markdown: pass.
- Live with `qwen3.5:4b`: memory 20/20 (e2e-memory-results.txt), chat 11/11, tasks 22/22.
- First live memory run found: a crash on messages mentioning tasks (a setting removed during
  editing), a planted instruction echoed back, and conflicting memories confusing the model.
  All fixed and covered by tests.
- Browser: remember, conflict/replace, recall, suggestion approval, forget, secret refusal,
  per-entry and global off, edit, delete. The only console error was the expected refusal.

## Resources
| Measure | Result |
|---|---|
| NOVA server memory | about 14 MB |
| Qwen 4B while loaded | about 4.5 GB |
| System prompt, before → after | 83 → 153 tokens (including a short question) |
| With 5 memories | 260 tokens |
| Retrieval over 500 memories | about 14 ms; 131 KB on disk |

## Limitations
- Matching is by words and a short list of ideas, not meaning: reworded or cross-language
  questions can miss a memory.
- Conflicts are detected only for common forms ("my X is…", "I live in…", "我的X是…").
- Commands and suggestions need fairly standard phrasing.
- The 4B model sometimes answers Simplified Chinese in Traditional characters, and may still
  mention what it cannot do.
- The sensitive-information filter is pattern based and will not catch everything.
