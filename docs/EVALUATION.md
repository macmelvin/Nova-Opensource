# Evaluation, 2026-12-11

This records the first build on the 9B model. The default is now 4B: see
[MODEL-COMPARISON.md](MODEL-COMPARISON.md).

## Hardware
MacBook Air (Mac15,12), Apple M3, 8 CPU cores (4P+4E), 10 GPU cores, 16 GB unified memory,
macOS 15.8.4.

## Model
`qwen3.5:9b` (ID d63f830f28d5), 9.7B parameters, NVFP4 4-bit quantisation, MLX runner,
7.6 GB download, 8192-token context, thinking disabled. Licence reported by `ollama show`:
Apache 2.0. Ollama 0.40.21 (official app, Homebrew cask `ollama-app`).

## Performance (raw data: benchmark-qwen3.5-9b.json; one run, other apps open)
| Measure | Result |
|---|---|
| First token, cold (includes 5.9 s load) | 8.4 s |
| First token, model loaded | 0.33–0.37 s on fresh single prompts |
| Generation speed | about 20 tokens/s (12–26) |
| Model memory | 8.1 GB, all on GPU |
| System free memory | 66% before, 26% after |
| Swap | 0 before, 3.0 GB after |

## Response quality (4 prompts, informal; not a benchmark)
- English one-line definition: good.
- Seven-step plan: well structured but verbose; cut off at the 400-token benchmark limit.
- Time arithmetic: correct.
- Chinese description of Singapore's weather: fluent, but **factually wrong** about the rainy
  and dry months.

## Tests
- Unit/server tests with a fake engine: 13/13 pass.
- Live end-to-end through `./run.sh` (e2e-results.txt): 11/11 pass. Covers streaming,
  multi-turn context, Chinese and English, Stop, shutdown, restart and saved history.
- Browser: one message sent and rendered with live Qwen; no console errors. Rename, Delete and
  the Stop button were not clicked in the browser (their API paths are tested).

## Local-only check
- No paid API SDKs or keys; Python standard library only.
- During live inference, `lsof` showed no non-loopback TCP connections from Ollama or Python
  (a point-in-time check, not continuous monitoring). Model download used the internet once.
- Ollama started with cloud disabled; cloud model names are refused.
- No BCOS or Mac mini addresses, code or data in this repository.

## Known limitations
1. Memory is tight: the model swaps on a 16 GB Mac with other apps open. Adding Whisper and
   Kokoro for voice will likely need a smaller model.
2. Markdown is shown as raw text (`**bold**`, `$...$`).
3. The model sometimes volunteers what it cannot do (e.g. "I have no internet access").
4. Factual errors are possible, as seen above.
5. Older turns are silently dropped after about 12,000 characters.
6. One reply at a time. Replies are capped at 1024 tokens with no notice when cut.
7. Conversations are not encrypted.
8. No project licence yet.
