# NOVA-005: Local voice, 2026-12-11

## Completion report
- **Delivered:** push-to-talk, transcript preview, spoken replies with interruption, English,
  Mandarin and mixed speech, text-only fallback.
- **Tests:** unit 68/68, Markdown pass, live voice 12/12, memory 20/20, chat 11/11, tasks 22/22.
- **Resources:** transcript 0.7 s and sound 2.0 s after release (median); Qwen 4.3–5.1 GB,
  whisper 0.5 GB while transcribing; memory pressure normal, no swap growth.
- **Limitations:** see below. After release the owner used it with a real microphone and
  reported that it works well; accuracy with a human voice has not been measured.
- **Git:** `0fb95be`; follow-up `ec7c62a` lets NOVA tell the time and date.

## Setup and use
`tools/setup_voice.sh` once (installs whisper.cpp, downloads a 190 MB model, checks its SHA-256).
Without it NOVA works as before, text only.

- **Hold 🎤**, speak, release. The transcript appears in the message box: check it, press Send.
- **Speak replies** (off by default) reads answers aloud, sentence by sentence.
- **Stop speaking**, Esc, pressing 🎤 or sending a message interrupts. Esc also cancels a recording.
- Language: Auto, English or 中文. Maximum recording 60 seconds.

Spoken input goes through the same path as typing, so tasks still need the confirmation form and
deleting or replacing a memory still needs a click. There is no voice "yes".

## Engines and licences
| Part | Choice | Licence |
|---|---|---|
| Recognition | whisper.cpp 1.9.6 | MIT |
| Model | Whisper small, `ggml-small-q5_1.bin` | MIT |
| Speech | macOS voices Daniel (en-GB) and Tingting (zh-CN), via `say` | macOS licence: system voices are for **personal, non-commercial use** |

## Benchmark (M3, 16 GB; synthetic speech from macOS voices)
22 sentences, clean and with added noise (`tools/voice_bench.py`, raw data `voice-bench.json`).
Error rate counts words (English) and characters (Chinese), clean / noisy.

| Model | English | Mandarin | Mixed | Median time | Peak memory |
|---|---|---|---|---|---|
| small (chosen) | 0 / 0 % | 5.8 / 5.8 % | 9.7 / 3.2 % | 0.74 s | 0.53 GB |
| large-v3-turbo q5 | 1.5 / 0 % | 1.9 / 2.9 % | 9.7 / 9.7 % | 4.9 s | 0.85 GB |

large-turbo is better at Mandarin but about six times slower here. To try it:
`NOVA_WHISPER_MODEL=/path/to/ggml-large-v3-turbo-q5_0.bin ./run.sh`.

Without a prompt, small wrote 18 of 28 Chinese or mixed clips partly in Traditional characters.
With the prompt `以下是普通话的句子。`: 1 of 14, mixed/Mandarin error 6.6 %, English 0 %.

| Speech option | Time to produce a sentence | Memory | Notes |
|---|---|---|---|
| macOS `say` (chosen) | 0.4–0.5 s | 17 MB | Nothing to download, English and Chinese |
| Kokoro (N2.1a prototype) | 1.1–1.5 s after 0.6 s load | 560 MB | Needs `phonemizer`, which is GPL-3 |

## Reuse
- Copied from the N2.2 prototype: `resampler.js` (Fix 4) and `capture-worklet.js`.
- **Fix 6** (bilingual prompt): not adopted. It gave no accuracy gain on either model here, and its
  acceptance thresholds need the owner's own recordings, which have not been made. It remains unaccepted.
- **Fix 5** (latency work on large-turbo): not needed with the small model; its whisper.cpp patch was not used.
- Kokoro voice and the prototype servers were not reused (size, dependencies, licence).

## End-to-end performance (`e2e-voice-results.txt`)
Median after releasing the button, over seven turns: transcript **0.7 s**, first sentence of the
reply 1.5 s, **sound starts 2.0 s**.

With transcription deliberately run while Qwen 4B was writing: 1.5–1.8 s instead of 0.8 s.
Qwen peaked between 4.3 and 5.1 GB across runs, whisper 0.5 GB (only while transcribing). Lowest
free memory 46 %, memory pressure normal, no growth in swap.

## Privacy and security
- Microphone is open only while the button is held; no wake word, no background listening.
- Recordings stay in memory and are piped to whisper.cpp. None is saved or logged. Spoken replies
  use a temporary file that is deleted at once.
- Playback stops before the microphone opens and nothing plays while recording, so NOVA does not
  transcribe itself.
- Nothing is sent without pressing Send. No cloud speech service or browser speech API is used.
- Audio endpoints accept local same-origin requests only, with a size limit and format check;
  text is passed to `say` on standard input with its `[[...]]` commands removed.

## Tested
- Unit/server: 68 pass (9 new for voice). Markdown: pass.
- Live: voice 12/12, memory 20/20, chat 11/11, tasks 22/22.
- Browser with a **simulated** microphone: permission refused, no microphone, transcript preview
  (not auto-sent), mic released after use, Stop speaking, interrupt by mic, silence while
  recording, Esc cancel, short press, repeated recordings. One repeated recording came back empty;
  five further attempts all worked and it was not reproduced.
- One transcription in the first live run took 12.8 s; all others, and the rerun, were under 1 s
  when Qwen was idle. Cause not established.

## Limitations
- **Accuracy was measured only on synthetic voices**, so the figures are best case;
  expect more errors with accents, Singlish, far-field audio and fast code-switching.
- Chinese output is occasionally Traditional, and names and places can be misheard.
- Mixed replies are read by the Chinese voice, so English words sound accented.
- Needs macOS for spoken replies. Tested in the app's built-in browser, not Safari or Firefox.

## Installed app (NOVA-032)
The installed app looks for the speech model in `~/Library/Application Support/NOVA/models/`.
It was only ever in the source folder, so the microphone button stayed switched off and the
message pointed at `tools/setup_voice.sh`, which the app doesn't contain. Now:
**Setup & updates › Voice input** shows what is missing and downloads the 190 MB model
(checked against its SHA-256). The speech program still comes from Homebrew
(`brew install whisper.cpp`); the card says so. NOVA opens in your browser, so the microphone
permission is the browser's: allow the page in the browser, and the browser in
System Settings › Privacy & Security › Microphone. Errors now say which of these is missing.
