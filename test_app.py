"""Self-check with the real ffmpeg: python3 test_app.py"""
import base64, json, os, subprocess, tempfile, threading, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

tmp = Path(tempfile.mkdtemp())
media = tmp / "sd"
for d in ("DCIM", ".hidden", "Android/data/x"):
    (media / d).mkdir(parents=True)


def make(path, *args):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=0.5", *args, str(path)], check=True)


photo = media / "DCIM" / "foto 100% & #1.jpg"
make(tmp / "a.jpg", "-frames:v", "1")
(tmp / "a.jpg").rename(photo)
clip = media / "DCIM" / "klip.mp4"
make(clip)
for hidden in (media / ".hidden" / "x.jpg", media / "Android/data/x/y.jpg", tmp / "secret.jpg", media / "catatan.txt"):
    hidden.write_bytes(b"x")
(media / "DCIM" / "link.jpg").symlink_to(tmp / "secret.jpg")
os.utime(media / "DCIM" / "link.jpg", (0, 0), follow_symlinks=True)
os.environ.update(MEDIA_DIRS=str(media), CTRL_TOKEN="t" * 16)
import app

app.CACHE = tmp / "thumbs"
app.Handler.log_message = lambda *a: None
server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % server.server_port
GOOD = "Basic " + base64.b64encode(b"me:" + b"t" * 16).decode()


def get(path, auth=GOOD, **headers):
    try:
        r = urllib.request.urlopen(urllib.request.Request(base + path, headers={"Authorization": auth, **headers}), timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.read(), r.headers


assert get("/api/list", auth="")[0] == 401
data = json.loads(get("/api/list")[1])
names = [Path(i["p"]).name for i in data["items"]]
assert sorted(names) == ["foto 100% & #1.jpg", "klip.mp4", "link.jpg"], names
assert json.loads(get("/api/list?type=video")[1])["total"] == 1
for item in (photo, clip):
    status, body, _ = get("/thumb?p=" + quote(str(item)))
    assert status == 200 and body.startswith(b"\xff\xd8"), item.name
for bad in (tmp / "secret.jpg", media / "DCIM" / "link.jpg", media / "catatan.txt", "/etc/passwd"):
    assert get("/file?p=" + quote(str(bad)))[0] == 404, bad
status, body, headers = get("/file?p=" + quote(str(clip)), Range="bytes=4-7")
assert status == 206 and body == b"ftyp" and headers["Content-Range"].startswith("bytes 4-7/")
assert get("/file?p=" + quote(str(photo)))[1] == photo.read_bytes()


def post(paths, auth=GOOD, csrf=True):
    headers = {"Authorization": auth, **({"X-Ctrl": "1"} if csrf else {})}
    request = urllib.request.Request(base + "/api/delete", data=json.dumps({"paths": paths}).encode(), headers=headers)
    try:
        r = urllib.request.urlopen(request, timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.read()


assert post([str(photo)], auth="")[0] == 401
assert post([str(photo)], csrf=False)[0] == 403
assert photo.exists()
thumbs = len(list(app.CACHE.glob("*.jpg")))
status, body = post([str(photo), str(tmp / "secret.jpg"), str(media / "catatan.txt"), str(media), 5, "a\0b"])
assert status == 200 and json.loads(body)["deleted"] == [str(photo)], body
assert not photo.exists() and (tmp / "secret.jpg").exists() and (media / "catatan.txt").exists()
assert len(list(app.CACHE.glob("*.jpg"))) == thumbs - 1
assert json.loads(get("/api/list")[1])["total"] == 2
print("OK")
