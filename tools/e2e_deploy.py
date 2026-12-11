#!/usr/bin/env python3
"""A pretend 24/7 host on this computer: the real service, real processes, real model, in a
temporary folder on test ports, with made-up data. It is NOT a test of any other computer.

  python3 tools/e2e_deploy.py [--launchd]

--launchd also loads a temporary LaunchAgent under its own name, and removes it again.
"""
import json
import os
import plistlib
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))
import make_update  # noqa: E402
from nova import updates  # noqa: E402

PORT, OLLAMA_PORT = 8871, 11471
PASS = "correct horse battery"
results = []
cookie = ""


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("%s  %s %s" % ("PASS" if ok else "FAIL", name, "" if ok else str(detail)[:300]), flush=True)


def call(path, body=None, method="POST", port=PORT):
    global cookie
    link = HTTPConnection("127.0.0.1", port, timeout=200)
    link.request(method, path, None if method == "GET" else json.dumps(body or {}),
                 {"Content-Type": "application/json", "Cookie": cookie})
    reply = link.getresponse()
    data = reply.read()
    if reply.getheader("Set-Cookie") and reply.status == 200:
        cookie = reply.getheader("Set-Cookie").split(";")[0]
    try:
        return reply.status, json.loads(data)
    except ValueError:
        return reply.status, data.decode("utf-8", "replace")


def until(condition, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if condition():
                return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    return False


def up():
    return call("/api/version", method="GET")[0] == 200


def busy(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def processes():
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss=,command="], stdout=subprocess.PIPE).stdout
    return [(int(a), int(b), int(c), d) for a, b, c, d in
            (line.split(None, 3) for line in out.decode(errors="replace").splitlines())]


def below(pid):
    rows, found = processes(), {pid}
    for _ in range(4):
        found |= {r[0] for r in rows if r[1] in found}
    return [r for r in rows if r[0] in found]


def child_of(pid, words):
    return next((r[0] for r in processes() if r[1] == pid and words in r[3]), None)


def login():
    return call("/api/auth/login", {"passcode": PASS})[0] == 200


def titles():
    return [t["title"] for t in call("/api/tasks", method="GET")[1]["tasks"]]


def chat(message, out=None):
    cid = call("/api/conversations")[1]["id"]
    began = time.time()
    found = call("/api/chat", {"conversation_id": cid, "message": message})
    if out is not None:
        out.append((found[0], time.time() - began))
    return found


root = Path(tempfile.mkdtemp(prefix="nova-host-")).resolve()
home, agents = root / "home", root / "agents"
private, public = make_update.new_key(root / "key", passphrase=False)  # thrown away afterwards
env = dict(os.environ, NOVA_HOME=str(home), NOVA_LAUNCH_AGENTS=str(agents), PYTHONPATH=str(REPO),
           NOVA_SERVICE_INTERVAL="3", NOVA_UPDATE_KEY=str(public),
           NOVA_SERVICE_LABEL="local.nova.test023", PYTHONDONTWRITEBYTECODE="1")
env.pop("NOVA_MODEL", None)
service = None


def cli(*args):
    return subprocess.run([sys.executable, "-m", "nova.service"] + list(args), env=env, cwd=str(REPO),
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def start_service():
    log = open(str(root / "supervisor.log"), "ab")
    return subprocess.Popen([sys.executable, "-m", "nova.service", "run"], env=env, cwd=str(REPO),
                            stdout=log, stderr=log)


def state():
    return json.loads((home / "service-status.json").read_text(encoding="utf-8"))


try:
    # --- deployment
    done = cli("install", "--port", str(PORT), "--ollama-port", str(OLLAMA_PORT))
    check("install writes the service file and starts nothing",
          done.returncode == 0 and not busy(PORT) and not busy(OLLAMA_PORT), done.stdout)
    options = json.loads((home / "service.json").read_text())
    (home / "service.json").write_text(json.dumps(dict(options, keep_alive="15s")))

    # --- port conflict
    other = socket.socket()
    other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    other.bind(("127.0.0.1", PORT))
    other.listen(100)
    service = start_service()
    check("port taken by another program: NOVA waits and says so",
          until(lambda: state()["state"] == "waiting") and str(PORT) in state()["problem"])
    other.close()
    began = time.time()
    check("port freed: NOVA starts by itself", until(up))
    print("      started in %.1f s" % (time.time() - began))
    check("its own model server is up on a separate port", busy(OLLAMA_PORT))
    check("status command reports healthy",
          until(lambda: state()["state"] == "running", 20) and cli("status").returncode == 0)
    second = cli("run")
    check("a second service for the same data refuses to run",
          second.returncode == 0 and b"already running" in second.stdout, second.stdout)
    listeners = subprocess.run(["lsof", "-nP", "-a", "-iTCP", "-sTCP:LISTEN", "-p",
                                ",".join(str(r[0]) for r in below(service.pid))],
                               stdout=subprocess.PIPE).stdout.decode().splitlines()[1:]
    check("everything listens on this computer only; remote access is off",
          listeners and all("127.0.0.1:" in line for line in listeners) and not busy(8843), listeners)

    # --- first unlock
    check("set a passcode", call("/api/setup/passcode", {"passcode": PASS})[0] == 200)
    call("/api/tasks", {"title": "synthetic task on the host"})
    code, reply = chat("Reply with the single word: ready")
    check("the model replies", code == 200 and "ready" in str(reply).lower(), reply)
    memory = sum(r[2] for r in below(service.pid)) / 1024 / 1024
    print("      memory with the model loaded: %.1f GB (all NOVA processes)" % memory)

    # --- contention
    first, second_reply = [], []
    long = threading.Thread(target=chat, args=("Write 200 words about rain.", first))
    long.start()
    time.sleep(1.5)
    cid = call("/api/conversations")[1]["id"]
    code, reply = call("/api/chat", {"conversation_id": cid, "message": "hello"})
    check("a second question while busy is turned away politely", code == 409 and "still answering" in str(reply), (code, reply))
    check("tasks keep working while the model is busy", call("/api/tasks", method="GET")[0] == 200)
    long.join()

    def outside():
        link = HTTPConnection("127.0.0.1", OLLAMA_PORT, timeout=200)
        link.request("POST", "/api/generate", json.dumps(
            {"model": "qwen3.5:4b", "prompt": "Write 300 words about tea.", "stream": False, "think": False,
             "options": {"num_predict": 300, "num_ctx": 8192}}))
        link.getresponse().read()

    rival = threading.Thread(target=outside)
    rival.start()
    time.sleep(1)
    timed = []
    code, _ = chat("Reply with the single word: ready", timed)
    rival.join()
    check("with another program using the model, NOVA still answers", code == 200, timed)
    print("      that reply waited %.0f s" % timed[0][1])
    check("the model leaves memory when idle",
          until(lambda: not json.loads(subprocess.run(
              ["curl", "-s", "--noproxy", "*", "http://127.0.0.1:%d/api/ps" % OLLAMA_PORT],
              stdout=subprocess.PIPE).stdout)["models"], 60))
    print("      memory once idle: %.0f MB" % (sum(r[2] for r in below(service.pid)) / 1024))

    # --- single ownership
    twin_env = dict(env, NOVA_PORT=str(PORT + 1), NOVA_OLLAMA_URL="http://127.0.0.1:%d" % OLLAMA_PORT)
    twin_log = root / "twin.log"
    with open(str(twin_log), "wb") as log:
        twin = subprocess.Popen([sys.executable, "-m", "nova.server"], env=twin_env, cwd=str(REPO), stdout=log, stderr=log)
    until(lambda: "NOVA is at" in twin_log.read_text(), 30)
    check("a second NOVA on the same data runs nothing on a schedule",
          "No reminders or scheduled automations here" in twin_log.read_text(), twin_log.read_text())
    twin.terminate()
    twin.wait(20)

    # --- crash
    old_cookie = cookie
    nova = child_of(service.pid, "nova")
    os.kill(nova, signal.SIGKILL)
    check("killed outright: NOVA is started again", until(lambda: child_of(service.pid, "nova.start") not in (None, nova) and up()))
    cookie = old_cookie
    check("after a restart the old sign-in no longer works", call("/api/tasks", method="GET")[0] == 401)
    check("and the passcode is needed again", login() and titles() == ["synthetic task on the host"])

    # --- hang
    nova = child_of(service.pid, "nova.start")
    os.kill(nova, signal.SIGSTOP)
    check("frozen: NOVA is noticed, replaced and answering",
          until(lambda: child_of(service.pid, "nova.start") not in (None, nova) and up(), 120))
    login()

    # --- model server dies
    model = child_of(service.pid, "serve")
    nova = child_of(service.pid, "nova.start")
    os.kill(model, signal.SIGKILL)
    check("model server killed: it is started again", until(lambda: child_of(service.pid, "serve") not in (None, model) and busy(OLLAMA_PORT)))
    check("NOVA stayed up and signed in", child_of(service.pid, "nova.start") == nova and call("/api/tasks", method="GET")[0] == 200)

    # --- interrupted job
    service.send_signal(signal.SIGTERM)
    service.wait(60)
    check("stop: everything ends, ports are freed", until(lambda: not busy(PORT) and not busy(OLLAMA_PORT), 20))
    record = home / "data" / "automations" / "local.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    saved = json.loads(record.read_text()) if record.exists() else {"runs": [], "state": {}}
    saved.setdefault("runs", []).append({"id": "abc", "workflow": "x", "reason": "schedule",
                                         "time": "2026-12-11 03:00", "status": "running", "ms": 0,
                                         "items": 0, "new": 0, "error": ""})
    record.write_text(json.dumps(saved))
    service = start_service()
    until(up)
    runs = json.loads(record.read_text())["runs"]
    check("a job cut off mid-run is marked interrupted, not repeated",
          [r["status"] for r in runs if r["id"] == "abc"] == ["interrupted"] and len(runs) == len(saved["runs"]), runs)
    cookie = ""
    login()

    # --- backup and restore through the service
    (root / "backups").mkdir()
    key = call("/api/backup/newkey")[1]["key"]
    call("/api/backup/confirmkey", {"ending": key.split("-")[-1]})
    call("/api/backup/settings", {"folder": str(root / "backups"), "schedule": "daily", "time": "03:00",
                                  "keep": 5, "documents": False, "messages": False})
    made = call("/api/backup/run")[1]
    check("encrypted backup made", made.get("status") == "ok", made)
    call("/api/tasks", {"title": "added after the backup"})
    call("/api/backup/check", {"path": str(root / "backups" / made["file"]), "key": key})
    call("/api/backup/apply")
    nova = child_of(service.pid, "nova.start")
    call("/api/setup/restart")
    until(lambda: child_of(service.pid, "nova.start") not in (None, nova) and up())
    check("restore applied after a restart", login() and titles() == ["synthetic task on the host"], titles())

    # --- a bad deployment rolls itself back
    broken = root / "broken"
    shutil.copytree(str(REPO / "nova"), str(broken / "nova"), ignore=shutil.ignore_patterns("__pycache__"))
    (broken / "nova" / "server.py").write_text("this is not python (\n")
    updates.build(broken, root / "bad.novaupdate", "9.5.0", make_update.signer(private))
    check("a signed but broken update installs", call("/api/setup/update", {"path": str(root / "bad.novaupdate"), "without_backup": True})[0] == 200)
    call("/api/setup/restart")
    time.sleep(2)
    check("the service rolls back to the working version by itself", until(up, 90))
    cookie = ""
    note = login() and call("/api/setup/status")[1]["updates"]["state"]["note"]
    check("it explains why, and data is intact", "did not start" in str(note) and titles() == ["synthetic task on the host"], note)
    service.send_signal(signal.SIGTERM)
    service.wait(60)
    service = None
    check("final stop leaves no processes", until(lambda: not [r for r in processes() if str(root) in r[3]] and not busy(OLLAMA_PORT), 20))

    # --- real launchd
    if "--launchd" in sys.argv:
        plist = agents / "local.nova.test023.plist"
        content = plistlib.loads(plist.read_bytes())
        content["ThrottleInterval"] = 5
        plist.write_bytes(plistlib.dumps(content))
        try:
            started = cli("start")
            check("launchd starts the service", started.returncode == 0 and until(up), started.stdout)
            target = "gui/%d/local.nova.test023" % os.getuid()

            def job():
                text = subprocess.run(["launchctl", "print", target], stdout=subprocess.PIPE).stdout.decode()
                return next((int(l.split("=")[1]) for l in text.splitlines() if l.strip().startswith("pid =")), None)

            first_pid = job()
            os.kill(first_pid, signal.SIGKILL)
            check("launchd restarts a killed service", until(lambda: job() not in (None, first_pid) and up(), 120))
            cli("stop")
            check("stop ends it for good", until(lambda: not busy(PORT) and not busy(OLLAMA_PORT), 60))
        finally:
            cli("uninstall")
        gone = subprocess.run(["launchctl", "print", "gui/%d/local.nova.test023" % os.getuid()],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode != 0
        check("uninstall removes the service and keeps the data", gone and not plist.exists() and (home / "data" / "tasks").exists())
    else:
        cli("uninstall")
        check("uninstall removes the service file and keeps the data",
              not (agents / "local.nova.test023.plist").exists() and (home / "data" / "tasks").exists())
finally:
    if service is not None and service.poll() is None:
        service.send_signal(signal.SIGTERM)
        try:
            service.wait(60)
        except subprocess.TimeoutExpired:
            service.kill()
    print("\n%d/%d passed" % (sum(results), len(results)))
    if all(results):
        shutil.rmtree(str(root), ignore_errors=True)
    else:
        print("Left for inspection: %s" % root)
