"""Homedroid-ctrl: remote control panel. Python stdlib only."""
import hmac, json, os, select, signal, subprocess, sys, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN = os.environ.get("CTRL_TOKEN", "")
HD_URL = os.environ.get("HOMEDROID_URL", "http://127.0.0.1:8800").rstrip("/")
HD_PASSWORD = os.environ.get("HOMEDROID_PASSWORD", "")
ALLOW_SHELL = os.environ.get("ALLOW_SHELL") == "1"
RUN_TIMEOUT, MAX_OUTPUT, MAX_BODY = 30, 16 * 1024, 4096
INDEX = Path(__file__).with_name("index.html")
run_lock = threading.Lock()


class Fail(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def homedroid(path, body=None):
    """Call the Homedroid dashboard API. Returns (bytes, content type)."""
    if not HD_PASSWORD:
        raise Fail(503, "HOMEDROID_PASSWORD belum diisi")
    req = urllib.request.Request(
        HD_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + HD_PASSWORD, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read(), r.headers.get("Content-Type", "application/json")
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read())["error"]
        except Exception:
            message = "HTTP %d" % e.code
        # Never forward 401: the page would think its own token is wrong.
        raise Fail(502 if e.code == 401 else e.code, "Homedroid: " + message)
    except OSError as e:
        raise Fail(502, "Homedroid tidak bisa dihubungi: %s" % e)


def camera():
    return json.loads(homedroid("/api/camera")[0])


def run_shell(cmd):
    """Run one command; keep only the last MAX_OUTPUT bytes, kill the whole group on timeout."""
    env = {k: v for k, v in os.environ.items() if k not in ("CTRL_TOKEN", "HOMEDROID_PASSWORD")}
    p = subprocess.Popen(["/bin/sh", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    out, deadline, timed_out = b"", time.monotonic() + RUN_TIMEOUT, False
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([p.stdout], [], [], left)[0]:
                timed_out = True
                break
            chunk = os.read(p.stdout.fileno(), 4096)
            if not chunk:
                break
            out = (out + chunk)[-MAX_OUTPUT:]
        if not timed_out:
            try:
                p.wait(max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        if p.poll() is None or timed_out:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        p.wait()
        p.stdout.close()
    return {"exit": p.returncode, "timed_out": timed_out, "output": out.decode(errors="replace")}


def api(method, path, body):
    """Return a dict (sent as JSON) or (bytes, content type)."""
    route = (method, path)
    if route == ("GET", "/api/status"):
        return homedroid("/api/status")
    if route == ("POST", "/api/speak"):
        text = str(body.get("text", "")).strip()
        if not text or len(text) > 500:
            raise Fail(400, "Teks harus 1-500 karakter")
        return homedroid("/api/ai/speak", {"text": text})
    if route == ("POST", "/api/torch"):
        if not isinstance(body.get("on"), bool):
            raise Fail(400, '"on" harus true atau false')
        cam = next((c for c in camera().get("cameras", []) if c.get("flash")), None)
        if not cam:
            raise Fail(409, "Tidak ada kamera berflash")
        return homedroid("/api/camera/torch", {"id": cam["id"], "enabled": body["on"]})
    if route == ("POST", "/api/photo"):
        cams = camera().get("cameras", [])
        facing = "Front" if body.get("front") else "Rear"
        cam = next((c for c in cams if c.get("facing") == facing), None)
        if not cam:
            raise Fail(409, "Kamera %s tidak ditemukan" % facing)
        return homedroid("/api/camera/photo", {"id": cam["id"]})
    if route == ("GET", "/api/photo/latest"):
        names = [f["name"] for f in camera().get("files", []) if f["name"].endswith(".jpg")]
        if not names:
            raise Fail(404, "Belum ada foto")
        return homedroid("/api/camera/files/" + max(names))
    if route == ("POST", "/api/run"):
        if not ALLOW_SHELL:
            raise Fail(403, "Shell mati. Set ALLOW_SHELL=1 untuk mengaktifkan")
        cmd = str(body.get("cmd", "")).strip()
        if not cmd:
            raise Fail(400, "cmd kosong")
        if not run_lock.acquire(blocking=False):
            raise Fail(429, "Perintah lain masih berjalan")
        try:
            return run_shell(cmd)
        finally:
            run_lock.release()
    raise Fail(404, "Tidak ada endpoint itu")


class Handler(BaseHTTPRequestHandler):
    timeout = 15  # drop idle or slow clients

    def send(self, status, data, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self):
        try:
            path = self.path.split("?")[0]
            if self.command == "GET" and path == "/":
                return self.send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            if self.command == "GET" and path == "/health":
                return self.send(200, b'{"ok":true}')
            given = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(given, ("Bearer " + TOKEN).encode()):
                raise Fail(401, "Token salah")
            body = {}
            if self.command == "POST":
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                    if not 0 <= size <= MAX_BODY:
                        raise ValueError
                    body = json.loads(self.rfile.read(size) or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    raise Fail(400, "Body harus objek JSON, maksimal 4 KB")
            result = api(self.command, path, body)
            if isinstance(result, dict):
                return self.send(200, json.dumps(result).encode())
            self.send(200, *result)
        except Fail as e:
            self.send(e.status, json.dumps({"error": str(e)}).encode())

    do_GET = do_POST = handle_request


if __name__ == "__main__":
    if len(TOKEN) < 16:
        sys.exit("CTRL_TOKEN wajib diisi, minimal 16 karakter")
    address = (os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", "8787")))
    print("Homedroid-ctrl di %s:%d, shell %s" % (*address, "AKTIF" if ALLOW_SHELL else "mati"), flush=True)
    ThreadingHTTPServer(address, Handler).serve_forever()
