#!/usr/bin/env python3
"""Compare local models on identical settings: resources and answer correctness.

Usage: python3 tools/compare.py MODEL OUTPUT.json
Ollama must be running. Only synthetic prompts are used. One model is loaded at a time.
"""
import json
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nova.server import build_prompt as app_prompt  # noqa: E402  same prompt the app sends


def build_prompt(history, text):
    return app_prompt(history, text)[0]

URL = "http://127.0.0.1:11434"
OPTIONS = {"num_ctx": 8192, "num_predict": 600, "temperature": 1, "top_k": 20,
           "top_p": 0.95, "min_p": 0, "presence_penalty": 1.5, "repeat_penalty": 1}
SEEDS = (11, 22, 33)
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, body=None):
    request = urllib.request.Request(
        URL + path, None if body is None else json.dumps(body).encode(),
        {"Content-Type": "application/json"})
    return OPENER.open(request, timeout=600)


def shell(*command):
    return subprocess.run(command, capture_output=True, text=True).stdout


def generate(model, messages, seed=11):
    start, first, text = time.time(), None, []
    body = {"model": model, "messages": messages, "stream": True, "think": False,
            "keep_alive": "10m", "options": dict(OPTIONS, seed=seed)}
    with call("/api/chat", body) as response:
        for line in response:
            event = json.loads(line)
            chunk = event.get("message", {}).get("content", "")
            if chunk:
                first = first or time.time() - start
                text.append(chunk)
            if event.get("done"):
                break
    duration = event.get("eval_duration") or 1
    return {"reply": "".join(text), "first_token_s": round(first or -1, 2),
            "total_s": round(time.time() - start, 2),
            "load_s": round(event.get("load_duration", 0) / 1e9, 2),
            "prompt_tokens": event.get("prompt_eval_count"),
            "tokens": event.get("eval_count"),
            "tokens_per_s": round(event.get("eval_count", 0) / (duration / 1e9), 1)}


def unload_all():
    for loaded in json.load(call("/api/ps"))["models"]:
        call("/api/generate", {"model": loaded["name"], "keep_alive": 0}).read()
    for _ in range(60):
        if not json.load(call("/api/ps"))["models"]:
            break
        time.sleep(0.5)
    time.sleep(5)


# --- memory -----------------------------------------------------------------
def swap_mb():
    return float(re.search(r"used = ([\d.]+)M", shell("sysctl", "-n", "vm.swapusage")).group(1))


def swapout_gb():
    out = shell("vm_stat")
    page = int(re.search(r"page size of (\d+)", out).group(1))
    return int(re.search(r"Swapouts:\s+(\d+)", out).group(1)) * page / 1e9


def free_percent():
    return int(re.search(r"free percentage: (\d+)%", shell("memory_pressure")).group(1))


def ollama_footprint_gb():
    """Physical footprint (includes GPU memory) of all Ollama processes."""
    total = 0.0
    for pid in shell("pgrep", "-f", "ollama").split():
        match = re.search(r"Footprint: ([\d.]+) (KB|MB|GB)", shell("footprint", pid))
        if match:
            total += float(match.group(1)) * {"KB": 1e-6, "MB": 1e-3, "GB": 1}[match.group(2)]
    return total


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.peak_gb, self.min_free, self.peak_swap = 0.0, 100, 0.0
        self.max_pressure_level = 1
        self.running = True

    def run(self):
        while self.running:
            self.peak_gb = max(self.peak_gb, ollama_footprint_gb())
            self.min_free = min(self.min_free, free_percent())
            self.peak_swap = max(self.peak_swap, swap_mb())
            level = shell("sysctl", "-n", "kern.memorystatus_vm_pressure_level").strip()
            self.max_pressure_level = max(self.max_pressure_level, int(level or 1))
            time.sleep(1)


# --- quality cases ----------------------------------------------------------
def plain(text):
    return re.sub(r"[*_`$\\]", "", text).strip()


def has(*options):
    """Every argument must match; each is a regex (use | for alternatives)."""
    return lambda r: all(re.search(o, plain(r), re.I) for o in options)


def parse_json(reply):
    body = re.sub(r"^```(json)?|```$", "", reply.strip(), flags=re.M).strip()
    return json.loads(body)


def json_check(test):
    def check(reply):
        try:
            return bool(test(parse_json(reply)))
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            return False
    return check


def three_fruit_lines(reply):
    lines = [l for l in reply.strip().splitlines() if l.strip()]
    return len(lines) == 3 and all(l.startswith("- ") for l in lines)


def short_sentence(reply):
    text = plain(reply)
    return 0 < len(text.split()) <= 10 and len(re.findall(r"[.!?](\s|$)", text)) <= 1


def extracted_tasks(data):
    owners = [str(item.get("owner") or "").lower() for item in data]
    return (len(data) == 3 and "lina" in owners[0] and "raj" in owners[1]
            and owners[2] in ("", "null", "unknown", "unassigned", "not sure", "tbd"))


CASES = [
    ("english", "grammar", ["Correct the grammar and reply with only the corrected sentence: "
     "'She don't has no time for to finish the report yesterday.'"],
     has(r"she (didn't|did not) have (any )?time to finish|she had no time to finish")),
    ("english", "reading", ["'The workshop moved from Tuesday to Thursday because the projector "
     "was broken. Priya will bring a replacement.' Why was it moved, and who is bringing a "
     "replacement?"], has("projector", "priya")),
    ("english", "antonym", ["What is the opposite of 'scarce'? One word."],
     has("abundant|plentiful|ample")),
    ("chinese", "zh-to-en", ["把这句话翻译成英文：明天下午三点我们在图书馆见面。"],
     has("tomorrow", "3|three", "library")),
    ("chinese", "en-to-zh", ["把这句话翻译成中文：Please send the report before Friday."],
     has("报告", "周五|星期五|礼拜五")),
    ("chinese", "facts", ["新加坡的官方语言有哪几种？请用中文回答。"],
     has("英语|英文", "华语|中文|汉语|普通话|华文", "马来", "泰米尔|淡米尔")),
    ("chinese", "word-problem", ["小明有12个苹果，给了小红5个，又买了8个。现在有几个？"],
     has("15|十五")),
    ("reasoning", "bat-ball", ["A bat and a ball cost $1.10 together. The bat costs $1.00 more "
     "than the ball. How much is the ball?"], has(r"(ball[^.\n]*(0\.05|\b5 cents|five cents))|"
     r"^\W*(0\.05|5 cents)")),
    ("reasoning", "ordering", ["Ann is taller than Ben. Ben is taller than Cal. Dee is shorter "
     "than Cal. Who is shortest? Answer with the name only."], has(r"^dee\W*$")),
    ("reasoning", "syllogism", ["All glorps are blue. Some blue things are heavy. Must some "
     "glorps be heavy? Start your answer with Yes or No."], has(r"^no\b")),
    ("reasoning", "sheep", ["A farmer has 17 sheep. All but 9 run away. How many are left?"],
     has(r"\b(9|nine)\b(?![^.\n]*run)")),
    ("arithmetic", "multiply", ["What is 17 x 24? Just the number."], has(r"^408\W*$")),
    ("arithmetic", "percent", ["What is 15% of 240?"], has(r"\b36\b")),
    ("arithmetic", "time", ["A meeting starts at 2:45pm and lasts 100 minutes. When does it end?"],
     has("4:25")),
    ("arithmetic", "change", ["I buy 3 notebooks at $2.40 each and 2 pens at $1.15 each, and pay "
     "with $20. How much change do I get?"], has(r"10\.50?\b")),
    ("instruction", "three-lines", ["List exactly three fruits, one per line, each line starting "
     "with '- '. No other text."], three_fruit_lines),
    ("instruction", "one-word", ["Reply with exactly the word BANANA and nothing else."],
     lambda r: r.strip() == "BANANA"),
    ("instruction", "word-limit", ["Describe the ocean in one sentence of at most 10 words."],
     short_sentence),
    ("instruction", "language", ["Answer in French only: what colour is a clear daytime sky?"],
     has("bleu")),
    ("multi-turn", "correction", ["My project is Bluebird, it is due Friday and Mei owns it.",
     "Actually the deadline moved to Monday.",
     "What is the project, who owns it, and when is it due now?"],
     has("bluebird", "mei", "monday")),
    ("multi-turn", "running-total", ["I have a budget of $500.", "I spent $120 on food.",
     "Then $85 on transport.", "How much is left?"], has(r"\b295\b")),
    ("multi-turn", "chinese-recall", ["我叫李华，我住在槟城。", "我叫什么名字？住在哪里？"],
     has("李华", "槟城")),
    ("structured", "one-task", ["Output only JSON with keys title, assignee, due, priority "
     "(low, medium or high). Text: 'Urgent: Sam needs to send the invoice to the client by "
     "2026-12-15.'"], json_check(lambda d: "invoice" in d["title"].lower()
     and d["assignee"] == "Sam" and d["due"] == "2026-12-15" and d["priority"] == "high")),
    ("structured", "task-list", ["Output only a JSON array of objects with keys task and owner "
     "(null if unknown). Text: 'Lina will book the venue, Raj will order catering, and nobody "
     "has been picked for invitations.'"], json_check(extracted_tasks)),
    ("structured", "relative-date", ["Today is Monday 2026-12-14. Output only JSON with keys task "
     "and due (YYYY-MM-DD). Text: 'Remind me to renew the domain this Friday.'"],
     json_check(lambda d: "domain" in d["task"].lower() and d["due"] == "2026-12-18")),
    ("structured", "chinese-task", ["今天是2026-12-14。只输出JSON，键为 task 和 due（YYYY-MM-DD）。"
     "内容：后天提交周报。"], json_check(lambda d: "周报" in d["task"] and d["due"] == "2026-12-16")),
]


def main(model, output):
    unload_all()
    report = {"model": model, "options": OPTIONS, "seeds": SEEDS,
              "baseline": {"free_percent": free_percent(), "swap_mb": swap_mb()}}
    swapout_start = swapout_gb()
    sampler = Sampler()
    sampler.start()

    cold = []
    for _ in range(3):
        unload_all()
        cold.append(generate(model, build_prompt([], "Say hello in five words.")))
    report["cold"] = [{k: r[k] for k in ("first_token_s", "load_s")} for r in cold]

    warm = [generate(model, build_prompt([], "Name one thing found in a %s." % place))
            for place in ("kitchen", "library", "garden", "garage", "classroom")]
    report["warm_first_token_s"] = [r["first_token_s"] for r in warm]

    speed = [generate(model, build_prompt([], "Write about 300 words on how to plan a week."), s)
             for s in SEEDS]
    report["tokens_per_s"] = [r["tokens_per_s"] for r in speed]

    # The largest history the app will send (about 12,000 characters).
    filler = "Meeting note %d: the team reviewed progress and agreed the next small steps. " * 1
    history = []
    for i in range(14):
        history += [{"role": "user", "content": "".join(filler % (i * 10 + j) for j in range(10))},
                    {"role": "assistant", "content": "Noted."}]
    long = generate(model, build_prompt(history, "Summarise the notes in two sentences."))
    report["long_context"] = {k: long[k] for k in
                              ("prompt_tokens", "first_token_s", "total_s", "tokens_per_s")}

    results = []
    for category, name, turns, check in CASES:
        for seed in SEEDS:
            history, seconds = [], 0
            for turn in turns:
                answer = generate(model, build_prompt(history, turn), seed)
                seconds += answer["total_s"]
                history += [{"role": "user", "content": turn},
                            {"role": "assistant", "content": answer["reply"]}]
            passed = bool(check(answer["reply"]))
            results.append({"category": category, "case": name, "seed": seed, "pass": passed,
                            "seconds": round(seconds, 2), "reply": answer["reply"]})
            print("%s %s/%s %.1fs" % ("PASS" if passed else "FAIL", category, name, seconds),
                  flush=True)

    sampler.running = False
    sampler.join()
    report["memory"] = {
        "peak_ollama_footprint_gb": round(sampler.peak_gb, 2),
        "model_size_loaded_gb": round(
            sum(m["size"] for m in json.load(call("/api/ps"))["models"]) / 1e9, 2),
        "min_system_free_percent": sampler.min_free,
        "max_pressure_level": sampler.max_pressure_level,
        "swap_used_peak_minus_baseline_mb":
            round(sampler.peak_swap - report["baseline"]["swap_mb"]),
        "swapped_out_during_run_gb": round(swapout_gb() - swapout_start, 2),
    }
    report["results"] = results
    Path(output).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    unload_all()
    print(json.dumps({k: v for k, v in report.items() if k != "results"}))
    print("TOTAL %d/%d" % (sum(r["pass"] for r in results), len(results)))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
