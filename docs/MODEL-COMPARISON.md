# NOVA-002: Qwen 4B vs 9B on M3 MacBook Air (16 GB), 2026-12-11

**Recommendation: make `qwen3.5:4b` the default; keep 9B installed as an option.**

| | 4B | 9B |
|---|---|---|
| Model ID | `7f3251fa6878` | `d63f830f28d5` |
| Parameters / quantisation | 4.5B / NVFP4 | 9.7B / NVFP4 |
| Download | 4.0 GB | 7.6 GB |
| Licence (`ollama show`) | Apache 2.0 | Apache 2.0 |

## Resources
| | 4B | 9B |
|---|---|---|
| Cold start to first token (3 runs) | 1.2–1.4 s | 3.9–4.6 s |
| Warm first token, median of 5 | 0.17 s | 0.31 s |
| Generation speed (3 runs) | 25.1 tok/s | 7.8–13.4 tok/s |
| Full-history prompt (2700 tokens), first token | 7.0 s | 26.3 s |
| Peak Ollama memory footprint | 7.0 GB | 9.6 GB |
| Lowest system free memory | 42% | 14% |
| Highest memory pressure level | 1 (normal) | 2 (warning) |
| Swap used, increase over baseline | 0 MB | 624 MB |
| Swapped out during run | 0 GB | 0.76 GB |

## Correctness (26 cases x 3 seeds, automatic checks)
| Category | 4B | 9B |
|---|---|---|
| English | 9/9 | 9/9 |
| Chinese | 12/12 | 12/12 |
| Reasoning | 11/12 | 12/12 |
| Arithmetic | 12/12 | 12/12 |
| Instruction following | 10/12 | 11/12 |
| Multi-turn context | 9/9 | 9/9 |
| Structured task output | 11/12 | 9/12 |
| **Total** | **74/78** | **74/78** |

All failed replies were read and are real failures:
- 4B: one wrong syllogism; one leaked `</think>` tag with a duplicated list; one refusal to
  reply with a single word (cited the system prompt); one task assigned the wrong owner.
- 9B: one sentence over the word limit; two task lists that dropped the unassigned task; one
  wrong "this Friday" date.

## Live regression on 4B (e2e-results-4b.txt)
11/11 pass. Run with `--reuse-ollama` because NOVA was in use, so "the launcher starts and
stops Ollama" was not re-tested (it passed with 9B and does not depend on the model).

## Method and limits
Identical prompts, system prompt, sampling options, 8192 context, thinking off; one model
loaded at a time (compare.py, raw data in compare-*.json).
- Small test set: a tie on score does not show the models are equally capable. 9B is likely
  better at open-ended and harder work, which was not measured.
- Automatic checks; passing replies were not all read by hand.
- 4B ran first and other apps were open. Heat and existing swap (about 3.3 GB before each run)
  may have slowed 9B. An earlier 9B run measured about 20 tok/s.
- Voice was not loaded: 4B leaves more room, but whether voice fits is still untested.
