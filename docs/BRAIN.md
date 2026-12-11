# NOVA-006: AI Brain (read-only), 2026-12-11

> Since NOVA-017 it also reads Excel and PowerPoint, handles follow-up questions and has
> separate workspaces and notes: see [WORKSPACES.md](WORKSPACES.md).

## Using it
1. Open the **Brain** tab, press **Choose…** (or type a folder path), then **Add folder** and confirm.
2. Search there, or press **Ask NOVA**. In chat, tick **Use my documents**.
3. Each answer lists its sources: file name, lines or page, date changed and an excerpt.

Formats: Markdown, plain text, CSV, HTML, Word (`.docx`), PDF with a text layer. No new
dependencies: SQLite full-text search (in Python), PDF text through macOS PDFKit.

## How it works
- Documents are cut into passages of about 600 characters. At most 5 passages (2,400
  characters) go to Qwen; never a whole folder or long file.
- Chinese is indexed as pairs of characters; English with word stemming.
- When you ask in chat, Qwen first suggests synonyms and translations, which count for half.
- Before every search the folders are re-checked, so edited files are re-read and deleted
  files drop out immediately.
- If nothing matches, NOVA says so without asking the model.
- The source list comes from the index, not the model, so file names cannot be invented.

## Do we need semantic search?
Measured on 12 made-up documents (`tests/brain_corpus.py`):

| Questions | Keyword search alone | With Qwen's extra words |
|---|---|---|
| 18 using the documents' wording (English, Chinese) | 18/18 right file first | 18/18 |
| 5 reworded or asked in the other language | **0/5** found | **5/5** in top five, 3/5 first |

The gap was real, and was closed without an embedding model, at a cost of roughly 1–2 s per
question. Revisit if real documents show misses. The Brain tab's Search is keyword only.

## Safeguards
- Only folders you add. Refused: home folder or disk, system and library folders, hidden
  folders, external and network drives (`/Volumes`), NOVA's own data, overlapping folders.
- Symlinks are never followed, including a folder later swapped for a link. Files are never changed.
- Skipped: hidden files, files whose names suggest passwords or keys. Lines that look like
  passwords, keys, NRIC or card numbers are removed before indexing (pattern based).
- The index is `data/brain/index.db` (permissions 0600, ignored by Git, not encrypted).
  Removing a folder erases its text from the index.
- Document text is passed to Qwen as quoted data with an order not to obey it. Documents cannot
  save memories or tasks: nothing in an answer is executed. Links in these answers are not clickable.
- Only local same-origin requests can add, search or remove folders. Nothing leaves the Mac.

## Test results
- Unit/server: 88 pass (19 new). Markdown: pass.
- Live AI Brain with `qwen3.5:4b`: **27/27** (`e2e-brain-results.txt`): answers with correct
  citations from md, txt, csv, docx and pdf in English and Chinese; "the documents don't say";
  conflicting prices both reported; planted instruction ignored; edit, delete and restart.
- Regressions: chat 11/11, memory 20/20, tasks 22/22, voice 12/12.
- Browser: add, refusal of home folder, refresh, search, ask, sources kept after reopening,
  no clickable links, remove folder. The **Choose…** system dialog was not exercised.

## Resources
| Measure | Result |
|---|---|
| Index 1,000 files (4.2 MB text, 8,000 passages) | 1.3 s, 11.5 MB on disk, 29 MB memory |
| Check 1,000 files for changes / search | 4 ms / 5 ms |
| Re-index one edited file | 11 ms |
| Answer from documents (median, including extra words) | 2.8 s |
| Extra downloads or models | none |

## Limitations
- Only synthetic documents have been tested. No real documents have been indexed.
- No scanned PDFs or images (no OCR).
- The 4B model can misread or over-explain, especially when documents disagree; check the excerpt.
- A citation number can point to the wrong passage; the listed sources are always real files.
- The injection test passing does not guarantee every hostile document will be ignored.
- Traditional and Simplified Chinese do not match each other.
- Limits: 5,000 files, 10 MB per file. iCloud Drive folders under `~/Library` are refused.
