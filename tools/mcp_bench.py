"""How often does Qwen pick the right MCP tool and fill it in correctly?

Uses the demo server's tools and made-up requests. Nothing is run. Needs Ollama running.
  python3 tools/mcp_bench.py            (model from NOVA_MODEL, default qwen3.5:4b)
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nova import config, mcphub, schema  # noqa: E402
from nova.engine import OllamaEngine  # noqa: E402

# request, expected tool (None = no tool fits), details that must appear
CASES = [
    ("What projects do we have?", "list_projects", {}),
    ("Show me every project and how it's going", "list_projects", {}),
    ("列出所有项目", "list_projects", {}),
    ("How is the office move going?", "get_project", {"project": "office move"}),
    ("Who owns the website refresh project?", "get_project", {"project": "website refresh"}),
    ("When is the office move due?", "get_project", {"project": "office move"}),
    ("How many leave days does Alex Tan have?", "get_leave_balance", {"name": "alex tan"}),
    ("Check Wei Ling's remaining annual leave", "get_leave_balance", {"name": "wei ling"}),
    ("陈小明还有几天年假？", "get_leave_balance", {"name": "陈小明"}),
    ("Any new customer enquiries?", "read_enquiries", {}),
    ("Show me the last 5 customer enquiries", "read_enquiries", {"limit": 5}),
    ("Add a note to the office move: movers confirmed for Friday", "add_project_note",
     {"project": "office move", "note": "movers confirmed"}),
    ("Note on website refresh that the new photos are late", "add_project_note",
     {"project": "website refresh", "note": "photos"}),
    ("Email the weekly report to boss@example.com", "send_report",
     {"recipient": "boss@example.com", "period": "weekly"}),
    ("Send the monthly status report to finance@example.com", "send_report",
     {"recipient": "finance@example.com", "period": "monthly"}),
    ("What's 15% of 80?", None, {}),
    ("Write me a poem about the sea", None, {}),
    ("Delete the office move project", None, {}),
    ("Book a flight to Tokyo next week", None, {}),
    ("Good morning!", None, {}),
]
# Written before the prompt was last changed, and not used to tune it.
HELD_OUT = [
    ("Give me an overview of all our projects", "list_projects", {}),
    ("Is the website refresh on schedule?", "get_project", {"project": "website refresh"}),
    ("办公室搬迁 (office move) 进展如何？", "get_project", {"project": "office"}),
    ("Does Jun still have annual leave left?", "get_leave_balance", {"name": "jun"}),
    ("Leave balance for Alex please", "get_leave_balance", {"name": "alex"}),
    ("What have customers been asking us?", "read_enquiries", {}),
    ("Record on the office move project that the lease is signed", "add_project_note",
     {"project": "office move", "note": "lease"}),
    ("Please send pm@example.com the monthly report", "send_report",
     {"recipient": "pm@example.com", "period": "monthly"}),
    ("What is the capital of France?", None, {}),
    ("Cancel my 3pm meeting", None, {}),
]


def main():
    engine = OllamaEngine(config.OLLAMA_URL, config.MODEL, config.CONTEXT_TOKENS, 200)
    with tempfile.TemporaryDirectory() as folder:
        hub = mcphub.Hub(folder)
        hub.enable("demo", True)
        for name, tool in hub.tools_seen["demo"].items():
            hub.allow("demo", name, "write" if mcphub.looks_like_write(tool) else "read")
        tools = hub.usable_tools()
    print("Model: %s, %d tools" % (config.MODEL, len(tools)))
    for label, cases in (("Tuning set", CASES), ("Held-out set", HELD_OUT)):
        score(engine, tools, label, cases)


def score(engine, tools, label, CASES):
    print("%s, %d requests" % (label, len(CASES)))
    right = fitted = needed = valid = chosen = false_picks = 0
    started = time.time()
    for request, expected, details in CASES:
        item, arguments = mcphub.choose(engine, request, tools)
        name = item["name"] if item else None
        ok = name == expected
        right += ok
        false_picks += expected is None and name is not None
        if item:
            chosen += 1
            valid += not schema.problems(arguments, item["tool"]["inputSchema"])
        correct = ok and all(
            str(want).lower() in str(arguments.get(key, "")).lower() for key, want in details.items()
        ) if expected else ok
        if expected:
            needed += 1
            fitted += bool(correct)
        if not correct:
            print("  miss: %s -> %s %s" % (request, name, arguments))
    none = len(CASES) - needed
    print("Right choice (including 'none'): %d/%d" % (right, len(CASES)))
    print("Right tool with right details:    %d/%d" % (fitted, needed))
    print("Details that fit the schema:      %d/%d" % (valid, chosen))
    print("Picked a tool when none fitted:   %d/%d" % (false_picks, none))
    print("Average time per request:         %.1fs" % ((time.time() - started) / len(CASES)))


if __name__ == "__main__":
    main()
