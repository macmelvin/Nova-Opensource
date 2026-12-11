#!/usr/bin/env python3
"""End-to-end test against the real model, launched through ./run.sh.

Needs Ollama not already running (so the launcher itself is tested), unless
--reuse-ollama is given. Set NOVA_MODEL to test another model.
Uses a temporary data folder and synthetic messages only.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8839
REUSE = "--reuse-ollama" in sys.argv
BASE = "http://127.0.0.1:%d" % PORT
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
results = []


def check(name, ok, evidence=""):
    results.append(ok)
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, evidence), flush=True)


def call(method, path, body=None):
    request = urllib.request.Request(
        BASE + path, None if body is None else json.dumps(body).encode(),
        {"Content-Type": "application/json"}, method=method)
    return OPENER.open(request, timeout=300)


def get(path):
    return json.load(call("GET", path))


def up(url):
    try:
        OPENER.open(url, timeout=2).read()
        return True
    except OSError:
        return False


def launch(data_dir):
    env = dict(os.environ, NOVA_PORT=str(PORT), NOVA_DATA_DIR=data_dir)
    process = subprocess.Popen([str(ROOT / "run.sh")], env=env, start_new_session=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if up(BASE + "/api/status"):
            return process
        time.sleep(0.5)
    os.killpg(process.pid, signal.SIGTERM)
    raise SystemExit("NOVA did not start")


def stop(process):
    os.killpg(process.pid, signal.SIGINT)  # what Ctrl+C does
    process.wait(timeout=20)
    time.sleep(2)


def external_connections():
    """Network connections of Ollama or NOVA that leave this computer."""
    out = subprocess.run(["lsof", "-nP", "-iTCP", "-a", "-c", "ollama", "-c", "Python",
                          "-c", "llama"], capture_output=True, text=True).stdout
    lines = [l for l in out.splitlines()[1:]]
    return [l for l in lines if "127.0.0.1" not in l and "[::1]" not in l], len(lines)


def chat(cid, message, watch_network=False):
    start, first, text, last, network = time.time(), None, "", None, None
    response = call("POST", "/api/chat", {"conversation_id": cid, "message": message})
    for line in response:
        last = json.loads(line)
        if last["type"] == "delta":
            first = first or time.time() - start
            text += last["text"]
            if watch_network and network is None:
                network = external_connections()
    print("      > %s\n      < %s  [first %.1fs, total %.1fs]" % (
        message, " ".join(text.split())[:160], first or -1, time.time() - start))
    return text, last["type"] == "done", network


def main():
    if not REUSE and up("http://127.0.0.1:11434/api/version"):
        raise SystemExit("Stop the running Ollama first.")
    with tempfile.TemporaryDirectory() as data:
        app = launch(data)
        try:
            status = get("/api/status")
            check("launcher starts Ollama and NOVA, model ready", status["ready"], status["model"])

            cid = json.load(call("POST", "/api/conversations", {}))["id"]
            text, done, network = chat(
                cid, "Hi. My project is called Bluebird and the deadline is Friday. "
                     "Reply in one sentence.", watch_network=True)
            check("basic conversation, streamed to completion", done and bool(text))
            check("no connections leave this computer during inference",
                  network is not None and network[1] > 0 and not network[0],
                  "%d local sockets" % (network[1] if network else 0))

            text, done, _ = chat(cid, "What is my project called, and when is it due?")
            check("multi-turn context", done and "bluebird" in text.lower()
                  and "friday" in text.lower())

            text, done, _ = chat(cid, "请用中文回答：我的项目叫什么名字？")
            check("Chinese reply with context",
                  done and any("一" <= c <= "鿿" for c in text)
                  and ("bluebird" in text.lower() or "蓝鸟" in text))

            text, done, _ = chat(cid, "Now in English: what is 17 + 25? Just the number.")
            check("switches back to English", done and "42" in text)

            # Stop mid-reply by closing the connection, as the Stop button does.
            other = json.load(call("POST", "/api/conversations", {}))["id"]
            response = call("POST", "/api/chat", {
                "conversation_id": other, "message": "Write a 500 word story about a lighthouse."})
            for _ in range(5):
                response.readline()
            response.close()
            time.sleep(3)
            saved = get("/api/conversations/" + other)["messages"]
            check("Stop keeps the partial reply",
                  len(saved) == 2 and saved[1]["complete"] is False)
            text, done, _ = chat(other, "Say OK.")
            check("accepts a new message after Stop", done and bool(text))

            before = get("/api/conversations/" + cid)["messages"]
        finally:
            stop(app)
        if REUSE:
            check("Ctrl+C stops NOVA and leaves the existing Ollama running",
                  not up(BASE + "/api/status") and up("http://127.0.0.1:11434/api/version"))
        else:
            check("Ctrl+C stops NOVA and the Ollama it started",
                  not up(BASE + "/api/status")
                  and not up("http://127.0.0.1:11434/api/version"))

        app = launch(data)
        try:
            check("history survives restart",
                  get("/api/conversations/" + cid)["messages"] == before,
                  "%d messages" % len(before))
            text, done, _ = chat(cid, "After the restart: remind me of the project name.")
            denies = any(p in text.lower() for p in ("cannot remember", "can't remember", "do not have access",
                                                     "don't have access", "no memory"))
            check("context works after restart", done and "bluebird" in text.lower() and not denies)
        finally:
            stop(app)

    print("%d/%d passed" % (sum(results), len(results)))
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
