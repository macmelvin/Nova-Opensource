"""Start NOVA on any system: a local-only Ollama if none is running, then NOVA.

Windows uses this through run.cmd. On a Mac, ./run.sh does the same job.
"""
import os
import signal
import subprocess
import threading
import time
import webbrowser
from urllib.parse import urlparse
from urllib.request import ProxyHandler, build_opener

from . import config, platforms

# NOVA_OLLAMA_URL can give NOVA its own model server, apart from other programs'.
OLLAMA = urlparse(config.OLLAMA_URL).netloc or "127.0.0.1:11434"
# Checks of this computer must never be sent through a system proxy.
urlopen = build_opener(ProxyHandler({})).open


def running():
    try:
        with urlopen("http://%s/api/version" % OLLAMA, timeout=2):
            return True
    except OSError:
        return False


def start_ollama(wait=15):
    """Returns the process this call started, or None if Ollama was already running."""
    if running():
        return None
    binary = platforms.find_ollama()
    if not binary:
        raise SystemExit("Ollama is not installed: https://ollama.com/download")
    config.LOG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(str(config.LOG_DIR / "ollama.log"), "ab") as log:
        process = subprocess.Popen([binary, "serve"], stdout=log, stderr=log,
                                   env=dict(os.environ, OLLAMA_HOST=OLLAMA, OLLAMA_NO_CLOUD="1"))
    for _ in range(wait):
        if running():
            return process
        time.sleep(1)
    process.terminate()
    raise SystemExit("Ollama did not start; see %s" % (config.LOG_DIR / "ollama.log"))


def tend(holder, stopping, interval=8):
    """Keep the model engine alive. If the one NOVA found running at start-up goes away (for example an old copy of
    NOVA that was still shutting down while this one opened), start NOVA's own. `holder[0]` is what we started."""
    while not stopping.wait(interval):
        if running():
            continue
        try:
            holder[0] = start_ollama()
        except SystemExit:
            pass  # not installed or did not start; the setup screen explains, and we try again later


def _stop(*_):
    raise KeyboardInterrupt


def when_ready(seconds=60):
    """Once NOVA answers: record that this version works, and open it."""
    from . import updates
    url = "http://%s:%d/" % (config.HOST, config.PORT)
    for _ in range(seconds * 2):
        try:
            with urlopen(url + "api/version", timeout=2):
                break
        except OSError:
            time.sleep(0.5)
    else:
        return
    updates.confirm(config.HOME)
    if os.environ.get("NOVA_OPEN") == "1":
        webbrowser.open(url)


def main():
    os.umask(0o077)
    app = os.environ.get("NOVA_APP") == "1"
    signal.signal(signal.SIGTERM, _stop)  # quitting the app stops everything tidily
    try:
        started = start_ollama()
    except SystemExit as problem:
        if not app:
            raise
        started = None  # the setup screen explains how to fix it
        print(problem, flush=True)
    holder, stopping = [started], threading.Event()
    try:
        from . import server
        if app:
            threading.Thread(target=when_ready, daemon=True).start()
        threading.Thread(target=tend, args=(holder, stopping), daemon=True).start()
        server.main()
    except KeyboardInterrupt:
        pass
    finally:
        stopping.set()
        if holder[0] is not None:  # stop only the Ollama started here
            holder[0].terminate()


if __name__ == "__main__":
    main()
