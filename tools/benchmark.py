#!/usr/bin/env python3
"""Measure a local model: load time, first-token latency, speed and memory.

Usage: python3 tools/benchmark.py MODEL [MODEL ...]
Uses fixed synthetic prompts only.
"""
import json
import re
import subprocess
import sys
import time
import urllib.request

URL = "http://127.0.0.1:11434"
PROMPTS = [
    ("short", "In one sentence, what is a local AI model?"),
    ("long", "Give me a practical seven-step plan for organising a small team's weekly tasks."),
    ("chinese", "请用中文简单介绍一下新加坡的天气。"),
    ("reasoning", "A meeting starts at 2:45pm and lasts 100 minutes. When does it end?"),
]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, body=None):
    request = urllib.request.Request(
        URL + path, None if body is None else json.dumps(body).encode(),
        {"Content-Type": "application/json"})
    return OPENER.open(request, timeout=600)


def shell(command):
    return subprocess.run(command, shell=True, capture_output=True, text=True).stdout.strip()


def memory():
    free = re.search(r"free percentage: (\d+)%", shell("memory_pressure"))
    swap = re.search(r"used = ([\d.]+)M", shell("sysctl -n vm.swapusage"))
    return {"system_free_percent": int(free.group(1)) if free else None,
            "swap_used_mb": float(swap.group(1)) if swap else None}


def run(model, prompt):
    start = time.time()
    first = None
    text = []
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "stream": True, "think": False,
            "options": {"num_ctx": 8192, "num_predict": 400}}
    with call("/api/chat", body) as response:
        for line in response:
            event = json.loads(line)
            chunk = event.get("message", {}).get("content", "")
            if chunk:
                first = first or time.time() - start
                text.append(chunk)
            if event.get("done"):
                break
    return {"first_token_s": round(first or 0, 2), "total_s": round(time.time() - start, 2),
            "tokens": event.get("eval_count"),
            "tokens_per_s": round(event["eval_count"] / (event["eval_duration"] / 1e9), 1),
            "load_s": round(event.get("load_duration", 0) / 1e9, 2),
            "reply": "".join(text)}


def main(models):
    for model in models:
        # Unload everything so the first run measures a cold load.
        for loaded in json.load(call("/api/ps"))["models"]:
            call("/api/generate", {"model": loaded["name"], "keep_alive": 0}).read()
        time.sleep(3)
        report = {"model": model, "before": memory(), "runs": {}}
        for name, prompt in PROMPTS:
            report["runs"][name] = run(model, prompt)
        for loaded in json.load(call("/api/ps"))["models"]:
            if loaded["name"] == model:
                report["loaded_gb"] = round(loaded["size"] / 1e9, 2)
                report["gpu_gb"] = round(loaded.get("size_vram", 0) / 1e9, 2)
        report["after"] = memory()
        print(json.dumps(report, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    main(sys.argv[1:])
