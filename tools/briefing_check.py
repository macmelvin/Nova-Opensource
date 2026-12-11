#!/usr/bin/env python3
"""Try the optional Qwen briefing summary on made-up tasks. Needs Ollama running."""
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nova import briefing, config  # noqa: E402
from nova.engine import OllamaEngine  # noqa: E402
from nova.tasks import TaskStore  # noqa: E402
from nova.when import now_sg  # noqa: E402

engine = OllamaEngine(config.OLLAMA_URL, config.MODEL, config.CONTEXT_TOKENS, 350)
with tempfile.TemporaryDirectory() as folder:
    store = TaskStore(Path(folder))
    day = lambda n: (now_sg().date() + timedelta(days=n)).isoformat()
    store.create({"title": "Send quotation to demo client", "due_date": day(-2), "priority": "high"})
    store.create({"title": "Team stand-up", "due_date": day(0), "due_time": "23:30"})
    task = store.create({"title": "Prepare slides", "due_date": day(3)})
    store.update(task["id"], {"status": "in_progress"})
    store.create({"title": "支付房租", "due_date": day(6), "priority": "urgent"})
    data = briefing.build(store.list())
    for chinese in (False, True):
        shown = 0
        for i in range(5):
            text = briefing.summarise(engine, data, chinese)
            shown += bool(text)
            print("  %s %d: %s" % ("zh" if chinese else "en", i + 1, text or "(rejected)"), flush=True)
        print("%s summaries shown: %d/5" % ("Chinese" if chinese else "English", shown))
