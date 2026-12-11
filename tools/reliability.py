#!/usr/bin/env python3
"""How often drafts commit to things nobody said, and summaries get dates wrong.

Uses the real model on made-up messages. Needs Ollama running.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nova import checks, config, whatsapp  # noqa: E402
from nova.engine import OllamaEngine  # noqa: E402

REPEATS = 5
DRAFTS = [("personal", "alex", ""), ("personal", "mum", ""), ("personal", "family", ""),
          ("business", "alex", ""), ("business", "supplier", ""),
          ("personal", "alex", "yes, 7pm is fine"), ("business", "alex", "I'm still working on it")]
SUMMARIES = [("personal", "alex"), ("personal", "mum"), ("personal", "family"),
             ("business", "alex"), ("business", "supplier")]


def main():
    engine = OllamaEngine(config.OLLAMA_URL, config.MODEL, config.CONTEXT_TOKENS, 350)
    with tempfile.TemporaryDirectory() as folder:
        key, link = os.urandom(32), whatsapp.SyntheticConnector()
        service = whatsapp.WhatsApp(folder, link)
        for account, chat, _ in DRAFTS:
            service.select(key, account, chat, True)
        bad = unflagged = total = 0
        for account, chat, wish in DRAFTS:
            for _ in range(REPEATS):
                draft = service.suggest(key, engine, account, chat, wish)
                problems = checks.unsupported(draft["text"], link.messages(account, chat), wish)
                total += 1
                bad += bool(problems)
                unflagged += bool(problems) and not draft.get("checks")
                if problems:
                    print("  draft %s/%s: %s -> %s" % (account, chat, draft["text"][:90].replace("\n", " "), problems[0]))
        print("DRAFTS with something unsupported: %d/%d; of those, shown without a warning: %d"
              % (bad, total, unflagged), flush=True)
        wrong = total = 0
        for account, chat in SUMMARIES:
            for _ in range(REPEATS):
                text = service.summary(key, engine, account, chat)
                body = text.split("\n\n⚠")[0]
                problems = checks.date_problems(body, link.messages(account, chat))
                total += 1
                wrong += bool(problems)
                if problems:
                    print("  summary %s/%s: %s%s" % (account, chat, problems, " (warned)" if "⚠" in text else ""))
        print("SUMMARIES with a wrong date: %d/%d" % (wrong, total))


if __name__ == "__main__":
    main()
