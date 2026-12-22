"""Self-check: python3 test_app.py"""
import json, os, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

calls = []


class Fake(BaseHTTPRequestHandler):
    """Stands in for the Homedroid dashboard."""
    def reply(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        calls.append((self.command, self.path, body, self.headers["Authorization"]))
        data = json.dumps({"cameras": [{"id": "0", "facing": "Rear", "flash": True}], "files": []}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    do_GET = do_POST = reply
    log_message = lambda *a: None


def serve(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % s.server_port


os.environ.update(CTRL_TOKEN="t" * 16, HOMEDROID_PASSWORD="secret-password", HOMEDROID_URL=serve(Fake), ALLOW_SHELL="1")
import app

app.Handler.log_message = lambda *a: None
base = serve(app.Handler)


def req(path, body=None, token="t" * 16):
    r = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                               headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(r, timeout=10) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


assert req("/api/status", token="wrong")[0] == 401
assert req("/api/run", {"cmd": "id"}, token="")[0] == 401
assert not calls
assert req("/")[0] == 200
assert req("/api/torch", {"on": True})[0] == 200
assert calls[-1][1] == "/api/camera/torch" and json.loads(calls[-1][2]) == {"id": "0", "enabled": True}
assert calls[-1][3] == "Bearer secret-password"
assert req("/api/torch", {"on": "yes"})[0] == 400
assert req("/api/speak", {"text": "halo"})[0] == 200 and calls[-1][1] == "/api/ai/speak"
assert req("/api/photo", {})[0] == 200 and calls[-1][1] == "/api/camera/photo"
assert req("/api/photo/latest")[0] == 404

out = json.loads(req("/api/run", {"cmd": "echo hi; printenv CTRL_TOKEN HOMEDROID_PASSWORD; true"})[1])
assert out["exit"] == 0 and out["output"] == "hi\n"
assert len(json.loads(req("/api/run", {"cmd": "head -c 100000 /dev/zero | tr '\\0' a"})[1])["output"]) == app.MAX_OUTPUT
app.RUN_TIMEOUT = 1
assert json.loads(req("/api/run", {"cmd": "sleep 20"})[1])["timed_out"]
app.ALLOW_SHELL = False
assert req("/api/run", {"cmd": "id"})[0] == 403
print("OK")
