"""AI engines. The server only depends on the `Engine` interface."""
import json
import time
import urllib.error
import urllib.request
from collections import deque
from urllib.parse import urlparse

from . import config, platforms


class EngineError(Exception):
    """A failure with a message that is safe and useful to show the user."""


# Yielded last when a reply was cut off by the length limit.
TRUNCATED = object()


class Engine:
    model = "none"

    def status(self):
        """Return {"ready": bool, "model": str, "detail": str}."""
        raise NotImplementedError

    def stream_chat(self, messages):
        """Yield reply text chunks. Closing the generator stops generation."""
        raise NotImplementedError

    def complete_json(self, messages, schema):
        """Return the model's full reply to a request for JSON. Callers must validate it."""
        raise NotImplementedError


class OllamaEngine(Engine):
    def __init__(self, base_url, model, context_tokens, max_reply_tokens, timeout=180):
        if urlparse(base_url).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("NOVA only talks to a model server on this computer")
        # Ollama can proxy "cloud" models through the local server: refuse them.
        if model.endswith("cloud"):
            raise ValueError("NOVA only runs models on this computer, not cloud models")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.context_tokens = context_tokens
        self.max_reply_tokens = max_reply_tokens
        self.timeout = timeout
        # Timings of recent replies, for the health screen. Numbers only, never any text.
        self.recent = deque(maxlen=20)
        # Ignore HTTP_PROXY so prompts can never be routed off the machine.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _open(self, path, body=None, timeout=None):
        request = urllib.request.Request(
            self.base_url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            return self._opener.open(request, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as err:
            if err.code == 404:
                raise EngineError(
                    "Model %s is not installed. Download it in Setup & updates › AI model." % self.model)
            raise EngineError("The model server returned an error (HTTP %d)." % err.code)
        except (urllib.error.URLError, OSError):
            raise EngineError("Cannot reach Ollama. Start it with: %s" % platforms.start_command())

    def status(self):
        try:
            with self._open("/api/tags", timeout=3) as response:
                names = [m.get("name") for m in json.load(response).get("models", [])]
        except (EngineError, OSError, ValueError) as err:
            return {"ready": False, "model": self.model, "detail": str(err)}
        if self.model not in names:
            return {"ready": False, "model": self.model,
                    "detail": "Model not installed. Download it in Setup & updates › AI model."}
        return {"ready": True, "model": self.model, "detail": "Running locally"}

    def models(self):
        """{"installed": [{name, bytes}], "loaded": [{name, bytes, gpu_bytes}]}, or None."""
        try:
            with self._open("/api/tags", timeout=3) as response:
                installed = [{"name": str(m.get("name")), "bytes": int(m.get("size") or 0)}
                             for m in json.load(response).get("models", [])]
            with self._open("/api/ps", timeout=3) as response:
                loaded = [{"name": str(m.get("name")), "bytes": int(m.get("size") or 0),
                           "gpu_bytes": int(m.get("size_vram") or 0)}
                          for m in json.load(response).get("models", [])]
        except (EngineError, OSError, ValueError, TypeError, AttributeError):
            return None
        return {"installed": installed, "loaded": loaded}

    def _timed(self, started, first, event):
        """Keep how long a reply took. `event` is Ollama's final message."""
        count, spent = event.get("eval_count"), event.get("eval_duration")
        self.recent.append({
            "ok": True, "seconds": round(time.time() - started, 2),
            "first_seconds": None if first is None else round(first - started, 2),
            "load_seconds": round((event.get("load_duration") or 0) / 1e9, 2),
            "tokens_per_second": round(count / (spent / 1e9), 1) if count and spent else None})

    def _failed(self):
        self.recent.append({"ok": False})

    def complete_json(self, messages, schema):
        body = {
            "model": self.model, "messages": messages, "stream": False, "think": False,
            "keep_alive": config.KEEP_ALIVE, "format": schema,
            "options": {"num_ctx": self.context_tokens, "num_predict": 200,
                        "temperature": 0, "presence_penalty": 0},
        }
        started = time.time()
        try:
            with self._open("/api/chat", body) as response:
                try:
                    event = json.load(response)
                    content = event["message"]["content"]
                except (OSError, ValueError, KeyError, TypeError):
                    raise EngineError("The model did not return a usable reply.")
        except EngineError:
            self._failed()
            raise
        self._timed(started, None, event)
        return content

    def stream_chat(self, messages):
        body = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "think": False,
            "keep_alive": config.KEEP_ALIVE,
            "options": {"num_ctx": self.context_tokens, "num_predict": self.max_reply_tokens},
        }
        started, first = time.time(), None
        try:
            with self._open("/api/chat", body) as response:
                try:
                    for line in response:
                        event = json.loads(line)
                        if event.get("error"):
                            raise EngineError("The model failed: %s" % event["error"])
                        text = event.get("message", {}).get("content", "")
                        if text:
                            first = first or time.time()
                            yield text
                        if event.get("done"):
                            self._timed(started, first, event)
                            if event.get("done_reason") == "length":
                                yield TRUNCATED
                            return
                except (OSError, ValueError):
                    raise EngineError("The connection to the model was interrupted.")
            raise EngineError("The model stopped before finishing its reply.")
        except EngineError:
            self._failed()
            raise
