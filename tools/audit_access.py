"""Knock on every door without signing in, on a throwaway NOVA.  python3 tools/audit_access.py"""
import json
import re
import sys
import tempfile
import threading
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nova import auth  # noqa: E402
from nova.server import NovaServer  # noqa: E402
from nova.store import Store  # noqa: E402

OPEN = {"/api/version", "/api/auth", "/api/auth/login"}


class Engine:
    model = "none"

    def status(self):
        return {"ok": False}


def main():
    source = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "nova").glob("*.py"))
    paths = sorted(set(re.findall(r'"(/api/[a-z0-9/_-]*)"', source)))
    paths = [p + "x" if p.endswith("/") else p for p in paths]
    data = Path(tempfile.mkdtemp()) / "data"
    login = auth.Auth(data, iterations=1000)
    login.set_passcode("correct horse battery")
    server = NovaServer(("127.0.0.1", 0), Engine(), Store(data), auth=login)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def knock(method, path, **headers):
        link = HTTPConnection("127.0.0.1", port, timeout=10)
        link.request(method, path, "{}" if method != "GET" else None,
                     dict({"Content-Type": "application/json"}, **headers))
        status = link.getresponse().status
        link.close()
        return status

    let_in, count = [], 0
    for path in paths:
        for method in ("GET", "POST", "PATCH", "DELETE"):
            if path in OPEN:
                continue
            count += 1
            status = knock(method, path)
            if status not in (401, 403, 404, 405, 501):
                let_in.append((method, path, status))
    print("Without signing in: %d requests on %d addresses, %d let in %s" % (count, len(paths), len(let_in), let_in))
    for name, headers in (("another website's name", {"Host": "evil.example:%d" % port}),
                          ("a request from another web page", {"Origin": "https://evil.example"})):
        print("%s: %s" % (name, "refused" if knock("GET", "/api/version", **headers) == 403 else "ACCEPTED"))
    guesses = [knock_login for knock_login in range(8)]
    statuses = []
    for n in guesses:
        link = HTTPConnection("127.0.0.1", port, timeout=30)
        link.request("POST", "/api/auth/login", json.dumps({"passcode": "wrong guess %d" % n}),
                     {"Content-Type": "application/json"})
        statuses.append(link.getresponse().status)
        link.close()
    print("Eight wrong passcodes: %s" % statuses)
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main()
