"""Settings. Every value can be overridden with an environment variable."""
import json
import os
from pathlib import Path

from . import platforms

ROOT = Path(__file__).resolve().parent.parent
# The installed app sets NOVA_HOME, so your data lives apart from the program and survives
# updates and removal. Run from the source folder, data stays beside it as before.
INSTALLED = bool(os.environ.get("NOVA_HOME"))
HOME = Path(os.environ["NOVA_HOME"]) if INSTALLED else platforms.home_for(ROOT)
LOG_DIR = HOME / "logs"

# The customer edition: passcode and encryption are required; WhatsApp and remote access
# are not part of it. The installed app sets this from inside its own bundle.
# On Windows the installer puts a "customer" file beside the program instead.
CUSTOMER = os.environ.get("NOVA_EDITION") == "customer" or (ROOT / "customer").is_file()

HOST = "127.0.0.1"  # deliberately not configurable: NOVA is local-only
PORT = int(os.environ.get("NOVA_PORT", "8830"))
MODELS = ("qwen3.5:4b", "qwen3.5:9b")


def _chosen_model():
    try:
        model = json.loads((HOME / "settings.json").read_text(encoding="utf-8"))["model"]
    except (OSError, ValueError, KeyError, TypeError):
        return MODELS[0]
    return model if model in MODELS else MODELS[0]


MODEL = os.environ.get("NOVA_MODEL") or _chosen_model()
OLLAMA_URL = os.environ.get("NOVA_OLLAMA_URL", "http://127.0.0.1:11434")
# How long the model stays in memory after a reply. The background service shortens it so
# other programs on the same computer get the memory back sooner.
KEEP_ALIVE = os.environ.get("NOVA_KEEP_ALIVE", "10m")
CONTEXT_TOKENS = int(os.environ.get("NOVA_CONTEXT_TOKENS", "8192"))
MAX_REPLY_TOKENS = int(os.environ.get("NOVA_MAX_REPLY_TOKENS", "1024"))
DATA_DIR = Path(os.environ.get("NOVA_DATA_DIR", str(HOME / "data")))

# Speech recognition (see tools/setup_voice.sh).
WHISPER_BIN = os.environ.get("NOVA_WHISPER_BIN", "")
WHISPER_MODEL = os.environ.get("NOVA_WHISPER_MODEL", str(HOME / "models" / "ggml-small-q5_1.bin"))

MAX_MESSAGE_CHARS = 8000
# Tokens kept free for the system prompt and saved memories when trimming history.
RESERVED_TOKENS = 700

# Condensed from the N1 personality specification.
SYSTEM_PROMPT = (
    "You are NOVA, a personal assistant running entirely on the user's own computer. "
    "Answer first, then add only what helps. Be natural, warm and direct; keep it short, "
    "with no flattery or filler. Use British spelling in English, and reply in the "
    "language the user writes in (Simplified Chinese if they write Simplified). Never invent facts: say when you are unsure or "
    "assuming. If something looks wrong or risky, say so once, then respect the user's "
    "decision. With bad news or stress, be calm and offer one next step. "
    "You have no internet access and cannot read files, send messages or take actions."
)
# Added only when a message mentions tasks or reminders, so other chat is unaffected.
TASK_NOTE = (
    " You cannot save, change or see tasks or reminders from this chat, so never say you "
    "have. To add one, the user can start a message with 'Remind me to' or '提醒我', or "
    "open Tasks."
)
# Added only when a chat has earlier turns, so a first message is not affected.
HISTORY_NOTE = (
    " The earlier messages in this chat are your saved history, even if NOVA was "
    "restarted since: use them naturally."
)
