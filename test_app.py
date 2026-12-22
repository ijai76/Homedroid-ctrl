"""Self-check with a fake adb and the real ffmpeg: python3 test_app.py"""
import base64, json, os, stat, sys, tempfile, threading, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
log = tmp / "shell.log"
(tmp / "adb").write_text(f"""#!{sys.executable}
import struct, sys, time
args = sys.argv[3:]
frame = struct.pack("<III", 72, 152, 1) + bytes([200, 30, 30, 255]) * (72 * 152)
if args == ["get-state"]:
    print("device")
elif args == ["exec-out", "screencap"]:
    sys.stdout.buffer.write(frame)
elif args[0] == "exec-out":
    while True:
        sys.stdout.buffer.write(frame); sys.stdout.flush(); time.sleep(0.05)
elif args[0] == "shell":
    open({str(log)!r}, "a").write(args[1] + "\\n")
""")
(tmp / "adb").chmod(stat.S_IRWXU)
os.environ.update(PATH=f"{tmp}:{os.environ['PATH']}", CTRL_TOKEN="t" * 16)
import app

app.Handler.log_message = lambda *a: None
server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % server.server_port
GOOD = "Basic " + base64.b64encode(b"me:" + b"t" * 16).decode()


def open_url(path, body=None, auth=GOOD, csrf=True):
    headers = {"Authorization": auth, **({"X-Ctrl": "1"} if csrf else {})}
    data = None if body is None else json.dumps(body).encode()
    try:
        return urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=headers), timeout=20)
    except urllib.error.HTTPError as e:
        return e


def post(body, **kw):
    return open_url("/api/input", body, **kw).status


assert open_url("/", auth="").status == 401
assert open_url("/", auth="Basic " + base64.b64encode(b"me:wrong").decode()).status == 401
assert open_url("/").status == 200
assert post({"type": "key", "key": "home"}, csrf=False) == 403
assert post({"type": "tap", "x": 0.5, "y": 0.5}) == 409  # no frame yet
assert not log.exists()

stream = open_url("/stream?w=360&fps=8")
data = stream.read(3000)
assert stream.status == 200 and b"--ffmpeg" in data and b"\xff\xd8" in data
assert app.screen == [72, 152]
assert json.load(open_url("/api/state")) == {"adb": "device", "streaming": True, "error": ""}
stream.close()

assert post({"type": "tap", "x": 1, "y": 0}) == 200
assert post({"type": "swipe", "x": 0, "y": 0, "x2": 1, "y2": 1, "ms": 300}) == 200
assert post({"type": "key", "key": "recent"}) == 200
assert post({"type": "text", "text": "a b; reboot $(id)"}) == 200
assert log.read_text().splitlines() == [
    "input tap 71 0", "input swipe 0 0 71 151 300", "input keyevent 187",
    "input text 'a%sb;%sreboot%s$(id)'"]
for bad in ({"type": "tap", "x": 2, "y": 0}, {"type": "tap", "x": True, "y": 0}, {"type": "key", "key": "reboot"},
            {"type": "text", "text": "a\nb"}, {"type": "shell"}):
    assert post(bad) == 400, bad
assert open_url("/stream?w=9999&fps=8").status == 400
print("OK")
