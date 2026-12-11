"""Start NOVA on any system: a local-only Ollama if none is running, then NOVA.

Windows uses this through run.cmd. On a Mac, ./run.sh does the same job.
"""
import os
import subprocess
import time
from urllib.request import urlopen

from . import config, platforms

OLLAMA = "127.0.0.1:11434"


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


def main():
    os.umask(0o077)
    started = start_ollama()
    try:
        from . import server
        server.main()
    except KeyboardInterrupt:
        pass
    finally:
        if started is not None:  # stop only the Ollama started here
            started.terminate()


if __name__ == "__main__":
    main()
