#!/usr/bin/env python3
"""Benchmark local speech recognition on synthetic speech made with macOS voices.

Usage: python3 tools/voice_bench.py [OUTPUT.json]
Synthetic voices are far clearer than people in a room: treat accuracy as a best case.
"""
import array
import io
import json
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ["ggml-small-q5_1.bin", "ggml-large-v3-turbo-q5_0.bin"]
FIX6_PROMPT = "以下是普通话和英语混合的语音。Please keep English words in English and 中文 in Chinese."
PROMPTS = {"none": "", "fix6": FIX6_PROMPT}

SENTENCES = {
    "english": [
        "Remind me to call Alice tomorrow at 3pm.",
        "What is the weather usually like in Singapore?",
        "Remember that my office is in Tampines.",
        "Can you help me write a short email to my supplier?",
        "Add a task to send the invoice on Friday.",
        "The meeting was moved because the projector was broken.",
        "Please explain how a car engine works.",
        "I prefer short answers in the morning.",
    ],
    "mandarin": [
        "提醒我明天下午三点给王经理打电话。",
        "新加坡的天气通常怎么样？",
        "记住我的办公室在淡滨尼。",
        "请帮我写一封简短的邮件给供应商。",
        "我最喜欢喝乌龙茶。",
        "会议改到星期四，因为投影仪坏了。",
        "请解释一下汽车发动机是怎么工作的。",
        "你记得我的项目叫什么名字吗？",
    ],
    "mixed": [
        "帮我 schedule 一个 meeting，明天下午三点。",
        "这个 project 的 deadline 是星期五。",
        "我今天要 send 一个 email 给 supplier。",
        "Remind me 明天去银行。",
        "这个 report 你可以帮我 check 一下吗？",
        "Please 帮我记住这个 password policy 很重要。",
    ],
}
# Enough Traditional-to-Simplified mapping for these sentences (script is not scored).
TRADITIONAL = str.maketrans(
    "記們給經電話請幫寫簡郵應烏龍會議為壞釋車發動機麼樣氣嗎這個銀喜歡辦濱點後現氣報",
    "记们给经电话请帮写简邮应乌龙会议为坏释车发动机么样气吗这个银喜欢办滨点后现气报")
NUMBERS = str.maketrans("一二三四五六七八九", "123456789")


def tokens(text, category):
    """English words, and single Chinese characters."""
    text = text.lower().translate(TRADITIONAL)
    text = re.sub(r"星期(\S)", lambda m: "星期" + m.group(1), text)
    text = text.translate(NUMBERS).replace("p.m.", "pm").replace("3 pm", "3pm")
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?|[一-鿿]", text)


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1]


def synthesise(voice, text):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "s.wav"
        subprocess.run(["say", "-v", voice, "--data-format=LEI16@16000", "-o", str(path), text],
                       check=True)
        return path.read_bytes()


def add_noise(data, snr_db=15):
    with wave.open(io.BytesIO(data)) as source:
        samples = array.array("h", source.readframes(source.getnframes()))
    power = sum(s * s for s in samples) / len(samples)
    sigma = (power / 10 ** (snr_db / 10)) ** 0.5
    rng = random.Random(1)
    noisy = array.array("h", (max(-32768, min(32767, int(s + rng.gauss(0, sigma))))
                              for s in samples))
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(16000)
        target.writeframes(noisy.tobytes())
    return out.getvalue()


def transcribe(model, audio, prompt):
    command = ["/usr/bin/time", "-l", "whisper-cli", "-m", str(ROOT / "models" / model),
               "-f", "-", "-l", "auto", "-nt", "-otxt"]
    if prompt:
        command += ["--prompt", prompt]
    start = time.time()
    run = subprocess.run(command, input=audio, capture_output=True, check=True)
    seconds = time.time() - start
    log = run.stderr.decode(errors="replace")
    peak = re.search(r"(\d+)\s+peak memory footprint", log)
    return (" ".join(run.stdout.decode(errors="replace").split()), seconds,
            int(peak.group(1)) / 1e6 if peak else 0)


def main(output):
    clips = []
    for category, sentences in SENTENCES.items():
        for i, sentence in enumerate(sentences):
            voice = ("Daniel", "Samantha")[i % 2] if category == "english" else "Tingting"
            audio = synthesise(voice, sentence)
            clips.append((category, "clean", sentence, audio))
            clips.append((category, "noisy", sentence, add_noise(audio)))
    rows = []
    for model in MODELS:
        transcribe(model, clips[0][3], "")  # warm the file cache
        for prompt_name, prompt in PROMPTS.items():
            for category, condition, sentence, audio in clips:
                heard, seconds, peak = transcribe(model, audio, prompt)
                expected = tokens(sentence, category)
                rows.append({"model": model, "prompt": prompt_name, "category": category,
                             "condition": condition, "reference": sentence, "heard": heard,
                             "errors": distance(expected, tokens(heard, category)),
                             "length": len(expected), "seconds": round(seconds, 2),
                             "peak_mb": round(peak)})
            print("done", model, prompt_name, flush=True)
    Path(output).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print("\n%-30s %-5s %-9s %-6s %8s %8s %8s" % (
        "model", "prompt", "category", "audio", "error %", "median s", "peak MB"))
    for model in MODELS:
        for prompt_name in PROMPTS:
            for category in SENTENCES:
                for condition in ("clean", "noisy"):
                    group = [r for r in rows if (r["model"], r["prompt"], r["category"],
                             r["condition"]) == (model, prompt_name, category, condition)]
                    print("%-30s %-5s %-9s %-6s %8.1f %8.2f %8d" % (
                        model, prompt_name, category, condition,
                        100 * sum(r["errors"] for r in group) / sum(r["length"] for r in group),
                        statistics.median(r["seconds"] for r in group),
                        max(r["peak_mb"] for r in group)))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "docs" / "voice-bench.json"))
