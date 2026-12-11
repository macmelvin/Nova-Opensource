#!/usr/bin/env python3
"""Live Smart Tasks test with the real model, launched through ./run.sh.

Uses temporary data and synthetic tasks. Shows one real macOS test notification.
Stop NOVA and Ollama first.
"""
import json
import tempfile
import time
import urllib.error
from datetime import timedelta
from pathlib import Path

import e2e
from e2e import check, call, get, launch, stop, up

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nova.when import now_sg  # noqa: E402


def send(method, path, body=None):
    try:
        with call(method, path, body) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as err:
        return err.code, json.load(err)


def main():
    if up("http://127.0.0.1:11434/api/version") and not e2e.REUSE:
        raise SystemExit("Stop the running Ollama first.")
    today = now_sg().date()
    day = lambda n: (today + timedelta(n)).isoformat()
    # sentence, words the title must contain, date, time, priority
    cases = [
        ("Remind me to call Ali tomorrow at 3pm", ["call", "ali"], day(1), "15:00", "normal"),
        ("Add a task: send the invoice to Mei in 3 days, urgent", ["invoice", "mei"], day(3), "", "urgent"),
        ("remind me to renew the car insurance on 2027-01-15", ["insurance"], "2027-01-15", "", "normal"),
        ("Please remind me to water the plants the day after tomorrow at 8am", ["water", "plants"], day(2), "08:00", "normal"),
        ("todo: buy printer paper", ["paper"], "", "", "normal"),
        ("提醒我明天下午三点给王经理打电话", ["王经理"], day(1), "15:00", "normal"),
        ("提醒我后天上午9点交周报，很重要", ["周报"], day(2), "09:00", "high"),
        ("添加任务：3天后预订机票", ["机票"], day(3), "", "normal"),
    ]
    with tempfile.TemporaryDirectory() as data:
        app = launch(data)
        try:
            saved = []
            for text, words, date, clock, priority in cases:
                started = time.time()
                status, result = send("POST", "/api/tasks/parse", {"text": text})
                draft = result.get("draft", {})
                title = draft.get("title", "").lower()
                ok = (status == 200 and all(w in title for w in words)
                      and (draft["due_date"], draft["due_time"], draft["priority"]) == (date, clock, priority)
                      and not result["questions"] and not result["notice"])
                check("draft: " + text, ok, "-> %r %s %s %s (%.1fs)" % (
                    draft.get("title"), draft.get("due_date"), draft.get("due_time"),
                    draft.get("priority"), time.time() - started))
                if status == 200 and draft.get("title"):
                    saved.append(draft)
            check("drafting alone stores nothing", get("/api/tasks")["tasks"] == [])

            for text in ("Remind me to call Ali next Friday", "提醒我明天三点开会"):
                result = send("POST", "/api/tasks/parse", {"text": text})[1]
                check("asks instead of guessing: " + text, bool(result["questions"]),
                      "; ".join(q["text"] for q in result["questions"]))

            ids = [send("POST", "/api/tasks", draft)[1]["id"] for draft in saved]
            check("tasks saved", len(get("/api/tasks")["tasks"]) == len(saved), str(len(saved)))
            status, _ = send("POST", "/api/tasks", saved[0])
            check("duplicate blocked", status == 409)
            result = send("POST", "/api/tasks/parse", {"text": cases[0][0]})[1]
            check("duplicate warned at draft time", bool(result["duplicate"]))
            path = "/api/tasks/" + ids[0]
            check("edit", send("PATCH", path, {"title": "Call Ali about the lease"})[0] == 200)
            check("complete", send("PATCH", path, {"status": "done"})[1]["status"] == "done")
            check("reopen", send("PATCH", path, {"status": "open"})[1]["status"] == "open")
            check("delete", send("DELETE", "/api/tasks/" + ids[1])[0] == 200)
            check("invalid data rejected", send("PATCH", path, {"due_date": "2026-13-40"})[0] == 400)

            now = now_sg()
            reminder = send("POST", "/api/tasks", {
                "title": "NOVA test reminder", "due_date": now.date().isoformat(),
                "due_time": now.strftime("%H:%M")})[1]
            fired = False
            for _ in range(60):
                time.sleep(1)
                fired = any(t["id"] == reminder["id"] and t["reminded_for"]
                            for t in get("/api/tasks")["tasks"])
                if fired:
                    break
            check("reminder sent to macOS while NOVA runs", fired)

            cid = send("POST", "/api/conversations", {})[1]["id"]
            text, done, _ = e2e.chat(cid, "Give me a two-column markdown table of two fruits and their colours.")
            check("chat still works and returns Markdown", done and "|" in text)
            before = get("/api/tasks")["tasks"]
        finally:
            stop(app)

        app = launch(data)
        try:
            check("tasks survive restart", get("/api/tasks")["tasks"] == before,
                  "%d tasks" % len(before))
        finally:
            stop(app)

    print("%d/%d passed" % (sum(e2e.results), len(e2e.results)))
    raise SystemExit(0 if all(e2e.results) else 1)


if __name__ == "__main__":
    main()
