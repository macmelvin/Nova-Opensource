"""Automation Studio with the real local model. Made-up data only; needs Ollama running.

  python3 tools/studio_check.py
"""
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nova import calendars, config, knowledge, mail, mcphub, studio, workflows  # noqa: E402
from nova.engine import OllamaEngine  # noqa: E402
from nova.tasks import TaskStore  # noqa: E402

# description -> sources it should read, output type
DRAFTS = [
    ("Every weekday at 8am, summarise my tasks and today's calendar", {"tasks", "calendar"}, "report"),
    ("Every day at 6pm give me a report of overdue tasks", {"tasks"}, "report"),
    ("When a new email arrives, track which ones need a reply", {"email"}, "tracker"),
    ("Keep a tracker of all our projects, update it every morning", {"mcp:list_projects"}, "tracker"),
    ("Track staff attendance every Friday at 5pm", {"mcp:list_attendance"}, "tracker"),
    ("Every Monday summarise my unread emails", {"email"}, "report"),
    ("每天早上9点总结我的任务和日历", {"tasks", "calendar"}, "report"),
    ("Every 2 hours check my calendar for clashes", {"calendar"}, "report"),
]
# Written after the rules above were last changed.
HELD_OUT = [
    ("Each evening, tell me what's still on my to-do list", {"tasks"}, "report"),
    ("Keep track of emails in my inbox that are waiting for me", {"email"}, "tracker"),
    ("Every morning at 7 brief me on today's meetings", {"calendar"}, "report"),
    ("每周一汇总我的邮件", {"email"}, "report"),
    ("Monitor project progress and keep a list", {"mcp:list_projects"}, "tracker"),
    ("Who was late this week? Check every Friday", {"mcp:list_attendance"}, "report"),
]
passed = []


def check(name, ok, note=""):
    passed.append(bool(ok))
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, note))


def main():
    engine = OllamaEngine(config.OLLAMA_URL, config.MODEL, config.CONTEXT_TOKENS, 350)
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        hub = mcphub.Hub(directory)
        hub.enable("demo", True)
        hub.allow("demo", "list_projects", "read")
        hub.allow("demo", "list_attendance", "read")
        tasks = TaskStore(directory / "tasks")
        tasks.create({"title": "Send revised quotation to Alex", "due_date": "2026-12-01"})
        tasks.create({"title": "Book the movers"})
        box = mail.Mail(directory, mail.DemoMail())
        made = studio.Studio(directory, tasks, calendars.Calendar(), box,
                             knowledge.Brain(directory / "brain", directory), hub, engine,
                             threading.Lock())
        key = b"k" * 32

        print("Model: %s\nPlain-language creation:" % config.MODEL)
        tools = [t for t in hub.usable_tools() if t["mode"] == "read"]
        for index, (text, wanted, output) in enumerate(DRAFTS + HELD_OUT):
            if index == len(DRAFTS):
                print("Held-out descriptions:")
            try:
                result, _ = workflows.draft(engine, text, tools, box.connector.accounts())
            except workflows.WorkflowError as err:
                check(text, False, str(err))
                continue
            got = {"mcp:" + s["tool"] if s["type"] == "mcp" else s["type"] for s in result["sources"]}
            check(text, got == wanted and result["output"]["type"] == output,
                  "" if got == wanted and result["output"]["type"] == output
                  else "read %s, made a %s" % (sorted(got), result["output"]["type"]))

        print("Templates:")
        for name in workflows.TEMPLATES:
            workflow_id = made.from_template(name)
            started = time.time()
            run = made.run_now(key, workflow_id, made.review(workflow_id)["approval"])
            output = made.view(key, workflow_id)["output"]
            check(name, run["status"] == "done", "%d items, %.1fs %s"
                  % (run["items"], time.time() - started, run["error"]))
            if not output:
                continue
            if output["summary"]:
                print("   summary: %s" % output["summary"].replace("\n", "\n   "))
            for total in output["totals"]:
                print("   %s" % total)
            if name == "email-follow-up":
                for row in output["rows"]:
                    print("   %-16s %s" % (row.get("label"), row["title"]))
    print("%d/%d passed" % (sum(passed), len(passed)))


if __name__ == "__main__":
    main()
