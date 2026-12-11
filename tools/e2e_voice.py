#!/usr/bin/env python3
"""Live voice test: synthetic speech through the real recogniser, Qwen and voices.

Uses temporary data. Stop NOVA and Ollama first. The microphone itself is not used.
"""
import json
import re
import statistics
import subprocess
import tempfile
import time

import e2e
from e2e import BASE, OPENER, call, chat, check, get, launch, stop, up
from e2e_tasks import send
from voice_bench import add_noise, synthesise


def post_audio(data, language="auto"):
    request = e2e.urllib.request.Request(
        BASE + "/api/voice/transcribe?language=" + language, data, {"Content-Type": "audio/wav"})
    with OPENER.open(request, timeout=120) as response:
        return json.load(response)


def heard(text, voice="Daniel", noisy=False):
    audio = synthesise(voice, text)
    result = post_audio(add_noise(audio) if noisy else audio)
    print("      said  %s\n      heard %s  [%.2fs]" % (text, result["text"], result["seconds"]))
    return result["text"]


def speak(text):
    start = time.time()
    with call("POST", "/api/voice/speak", {"text": text}) as response:
        audio = response.read()
    return audio, time.time() - start


def voice_turn(question, voice="Daniel"):
    """Full turn. Returns seconds: transcribe, first sentence ready, first audio ready."""
    audio = synthesise(voice, question)
    start = time.time()
    text = post_audio(audio)["text"]
    transcribed = time.time() - start
    cid = send("POST", "/api/conversations", {})[1]["id"]
    reply, sentence, audible = "", None, None
    with call("POST", "/api/chat", {"conversation_id": cid, "message": text}) as response:
        for line in response:
            event = json.loads(line)
            if event["type"] == "delta":
                reply += event["text"]
                m = re.search(r"^.{11,}?(?:[.!?](?=\s)|[。！？])", reply, re.S)
                if m and sentence is None:
                    sentence = (m.group(0), time.time() - start)
                    speak(sentence[0])  # the browser does this while the reply continues
                    audible = time.time() - start
    if sentence is None:
        sentence = (reply, time.time() - start)
        speak(reply)
        audible = time.time() - start
    print("      turn: transcribed %.2fs, first sentence %.2fs, sound starts %.2fs"
          % (transcribed, sentence[1], audible))
    return transcribed, sentence[1], audible


def swap_used():
    out = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout
    return float(re.search(r"used = ([\d.]+)M", out).group(1))


def free_percent():
    out = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True).stdout
    return int(re.search(r"(\d+)%", out).group(1))


def main():
    if up("http://127.0.0.1:11434/api/version") and not e2e.REUSE:
        raise SystemExit("Stop the running Ollama first.")
    swap_before, free_before = swap_used(), free_percent()
    with tempfile.TemporaryDirectory() as data:
        app = launch(data)
        try:
            status = get("/api/voice")
            check("voice is available", status["input"] and status["output"])

            text = heard("Remember that my favourite drink is oolong tea.")
            result = send("POST", "/api/memory/command", {"text": text})[1]
            check("spoken memory command is understood", result["action"] == "saved")
            text = heard("记住我的项目叫星河。", "Tingting")
            result = send("POST", "/api/memory/command", {"text": text})[1]
            check("spoken Mandarin memory command", result["action"] == "saved")
            text = heard("Forget my favourite drink.")
            result = send("POST", "/api/memory/command", {"text": text})[1]
            check("spoken forget only asks; nothing deleted",
                  result["action"] == "forget" and len(get("/api/memory")["items"]) == 2)

            text = heard("Remind me to call Alice tomorrow at 3pm.")
            draft = send("POST", "/api/tasks/parse", {"text": text})[1]["draft"]
            check("spoken task is drafted with time", draft.get("due_time") == "15:00", str(draft))
            check("spoken task is not saved without confirmation", get("/api/tasks")["tasks"] == [])
            text = heard("提醒我明天下午三点开会。", "Tingting")
            draft = send("POST", "/api/tasks/parse", {"text": text})[1]["draft"]
            check("spoken Mandarin task is drafted", draft.get("due_time") == "15:00", str(draft))

            text = heard("帮我 schedule 一个 meeting，明天下午三点。", "Tingting")
            check("mixed speech keeps both languages",
                  "meeting" in text.lower() and "下午" in text)
            text = heard("What is the capital of Japan?", noisy=True)
            check("speech with background noise", "japan" in text.lower())

            audio, seconds = speak("Your meeting is tomorrow at three.")
            check("spoken reply is produced", audio[:4] == b"RIFF", "%.2fs" % seconds)

            times = []
            for question in ["What is my favourite drink?", "What is the capital of Japan?",
                             "How do I boil an egg?", "What is six times seven?",
                             "Why is the sky blue?", "Give me one tip for better sleep."]:
                times.append(voice_turn(question))
            times.append(voice_turn("新加坡的天气怎么样？", "Tingting"))
            check("seven voice turns in a row", len(times) == 7)
            medians = [statistics.median(t[i] for t in times) for i in range(3)]
            print("MEDIAN seconds after you stop talking: transcript %.2f, first sentence %.2f, "
                  "sound %.2f" % tuple(medians))
            peak = 0
            for pid in subprocess.run(["pgrep", "-f", "ollama runner|llama-server|mlx"],
                                      capture_output=True, text=True).stdout.split():
                out = subprocess.run(["footprint", pid], capture_output=True, text=True).stdout
                m = re.search(r"Footprint: (\d+) MB", out)
                peak = max(peak, int(m.group(1)) if m else 0)
            print("RESOURCES Qwen %d MB; free memory %d%% before, %d%% now; swap %.0f -> %.0f MB"
                  % (peak, free_before, free_percent(), swap_before, swap_used()))
            count = len(get("/api/memory")["items"])
        finally:
            stop(app)

        app = launch(data)
        try:
            check("after restart: voice works and memory kept",
                  get("/api/voice")["input"] and len(get("/api/memory")["items"]) == count
                  and "japan" in heard("What is the capital of Japan?").lower())
        finally:
            stop(app)

    print("%d/%d passed" % (sum(e2e.results), len(e2e.results)))
    raise SystemExit(0 if all(e2e.results) else 1)


if __name__ == "__main__":
    main()
