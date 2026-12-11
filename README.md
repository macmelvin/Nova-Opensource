# NOVA

A local-first AI assistant powered by Qwen. Text chat, streamed replies, saved conversations.
Inference runs on your own computer through [Ollama](https://ollama.com): no API key, no
per-token charges.

## Requirements

- macOS on Apple Silicon with 16 GB RAM (what it has been tested on)
- Ollama 0.40 or later
- Python 3.9 or later (standard library only)
- The model, about 4 GB: `ollama pull qwen3.5:4b` (Apache 2.0)
- Optional larger model, about 7.6 GB: `ollama pull qwen3.5:9b`, then
  `NOVA_MODEL=qwen3.5:9b ./run.sh`. See [the comparison](docs/MODEL-COMPARISON.md)

## Run

```bash
cd ~/Projects/nova-opensource
./run.sh
```

Open http://127.0.0.1:8830/. Press Ctrl+C to stop. The first reply takes a few seconds while the
model loads.

| Setting | Default |
|---|---|
| `NOVA_PORT` | `8830` |
| `NOVA_MODEL` | `qwen3.5:4b` |
| `NOVA_CONTEXT_TOKENS` | `8192` |
| `NOVA_MAX_REPLY_TOKENS` | `1024` |
| `NOVA_DATA_DIR` | `./data` |

## Privacy

- NOVA listens on `127.0.0.1` only and refuses a model server on any other host.
- `run.sh` starts Ollama with cloud features disabled (`OLLAMA_NO_CLOUD=1`). If Ollama is
  already running, `run.sh` uses it with whatever settings it has.
- Conversations are stored unencrypted in `data/`, which Git ignores.

## Layout

| Path | Purpose |
|---|---|
| `nova/engine.py` | `Engine` interface and the Ollama implementation. Add other backends here |
| `nova/server.py` | Web server, API, streaming |
| `nova/store.py` | Conversation files |
| `nova/static/` | Interface |
| `docs/EVALUATION.md` | Measured performance, test evidence, known limitations |

## Test

```bash
python3 -m unittest discover -s tests -t .   # no model needed
python3 tools/e2e.py                         # live model; stop Ollama first
python3 tools/benchmark.py qwen3.5:4b        # Ollama must be running
```

## Licence

Not yet chosen. Until a LICENSE file is added, do not redistribute.
