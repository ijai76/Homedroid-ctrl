"""Homedroid-ctrl: web screen mirror and remote control over local ADB. Python stdlib + adb + ffmpeg."""
import base64, hmac, json, os, shlex, struct, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TOKEN = os.environ.get("CTRL_TOKEN", "")
SERIAL = "127.0.0.1:5555"
INDEX = Path(__file__).with_name("index.html")
KEYS = {"home": 3, "back": 4, "recent": 187, "power": 26, "wake": 224,
        "volup": 24, "voldown": 25, "enter": 66, "del": 67}
WIDTHS, RATES = (360, 480, 720), (4, 8, 12)
PIX_FMT = {1: "rgba", 2: "rgb0", 5: "bgra"}  # Android pixel formats screencap can emit
screen = [0, 0]          # size of the last captured frame, used to map touches
viewer = []              # processes of the one active stream
viewer_lock = threading.Lock()
stream_error = [""]       # why the last stream failed; an <img> cannot show it


class Fail(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def adb(*args, timeout=15):
    try:
        return subprocess.run(["adb", "-s", SERIAL, *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Fail(502, "ADB gagal: %s" % e)


def adb_state():
    """'device' when ready, otherwise ADB's own error text. Reconnects when needed."""
    r = adb("get-state")
    if r.stdout.strip() != b"device" and b"unauthorized" not in r.stderr:
        # Not for unauthorized: reconnecting would dismiss the "Allow USB debugging" dialog.
        if b"offline" in r.stderr:
            adb("disconnect", SERIAL)
        adb("connect", SERIAL)
        r = adb("get-state")
    return (r.stdout.strip() or r.stderr.strip()).decode(errors="replace")


def fraction(body, key):
    v = body.get(key)
    if type(v) not in (int, float) or not 0 <= v <= 1:
        raise Fail(400, "%s harus angka 0..1" % key)
    return v


def input_command(body):
    """Turn a browser event into one `input ...` shell line. Everything is validated or quoted."""
    kind = body.get("type")
    if kind == "key":
        if body.get("key") not in KEYS:
            raise Fail(400, "Tombol tidak dikenal")
        return "input keyevent %d" % KEYS[body["key"]]
    if kind == "text":
        text = body.get("text")
        if not isinstance(text, str) or not 0 < len(text) <= 200 or not (text.isascii() and text.isprintable()):
            raise Fail(400, "Teks 1-200 karakter, hanya huruf/angka/simbol ASCII")
        return "input text " + shlex.quote(text.replace(" ", "%s"))
    if kind in ("tap", "swipe"):
        w, h = screen
        if not w:
            raise Fail(409, "Layar belum tampil")
        keys = ("x", "y") if kind == "tap" else ("x", "y", "x2", "y2")
        points = [round(fraction(body, k) * ((h if k[0] == "y" else w) - 1)) for k in keys]
        if kind == "swipe":
            ms = body.get("ms")
            if type(ms) is not int or not 50 <= ms <= 3000:
                raise Fail(400, "ms harus 50..3000")
            points.append(ms)
        return "input %s %s" % (kind, " ".join(map(str, points)))
    raise Fail(400, "type tidak dikenal")


def send_input(body):
    command = input_command(body)
    if adb_state() != "device":
        raise Fail(502, "ADB belum tersambung")
    r = adb("shell", command)
    out = (r.stdout + r.stderr).decode(errors="replace")
    if r.returncode or "Exception" in out:
        hint = " Aktifkan 'Disable permission monitoring' di Developer options." if "INJECT_EVENTS" in out else ""
        raise Fail(502, "input gagal: %s%s" % (out.strip()[:200], hint))


def read_frame_header(data):
    w, h, fmt = struct.unpack_from("<III", data)
    if not (0 < w <= 4096 and 0 < h <= 4096) or fmt not in PIX_FMT:
        raise Fail(502, "Format screencap tidak didukung: %dx%d format %d" % (w, h, fmt))
    return w, h, fmt


def stop(processes):
    for p in processes:
        p.kill()


def open_stream(width, fps):
    """Start adb (raw frames) -> ffmpeg (multipart JPEG). Returns the two processes."""
    state = adb_state()
    if state != "device":
        raise Fail(502, "ADB: " + state)
    first = adb("exec-out", "screencap").stdout
    if len(first) < 12:
        raise Fail(502, "screencap kosong")
    w, h, fmt = read_frame_header(first)
    header = len(first) - w * h * 4  # 12 bytes on Android 8.1, 16 on newer
    if header not in (12, 16):
        raise Fail(502, "Ukuran screencap tidak cocok")
    screen[:] = w, h

    with viewer_lock:  # one viewer at a time: a second encoder would not fit in RAM
        stop(viewer)
        source = subprocess.Popen(["adb", "-s", SERIAL, "exec-out", "while screencap; do sleep %.3f; done" % (1 / fps)],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        encoder = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0",
             "-f", "rawvideo", "-pix_fmt", PIX_FMT[fmt], "-s", "%dx%d" % (w, h), "-i", "pipe:0",
             "-vf", "scale=%d:-2" % min(width, w), "-threads", "1", "-q:v", "8",
             "-f", "mpjpeg", "-flush_packets", "1", "pipe:1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        viewer[:] = source, encoder

    def pump():
        try:
            while True:
                head = source.stdout.read(header)
                # A size change (rotation) ends the stream; the page then reconnects.
                if len(head) < header or read_frame_header(head) != (w, h, fmt):
                    break
                pixels = source.stdout.read(w * h * 4)
                if len(pixels) < w * h * 4:
                    break
                encoder.stdin.write(pixels)
                encoder.stdin.flush()
        except (OSError, ValueError, Fail):
            pass
        finally:
            source.kill()
            try:
                encoder.stdin.close()
            except OSError:
                pass

    threading.Thread(target=pump, daemon=True).start()
    return source, encoder


def authorized(header):
    """HTTP Basic auth: any user name, password = CTRL_TOKEN."""
    try:
        password = base64.b64decode(header.removeprefix("Basic "), validate=True).split(b":", 1)[1]
    except (ValueError, IndexError):
        return False
    return hmac.compare_digest(password, TOKEN.encode())


class Handler(BaseHTTPRequestHandler):
    timeout = 15  # drop idle or stalled clients

    def send(self, status, data, ctype="application/json", extra=()):
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                     ("X-Frame-Options", "DENY"), ("X-Content-Type-Options", "nosniff"), *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def stream(self, query):
        try:
            width, fps = int(query.get("w", ["480"])[0]), int(query.get("fps", ["8"])[0])
        except ValueError:
            width = fps = 0
        if width not in WIDTHS or fps not in RATES:
            raise Fail(400, "w atau fps tidak valid")
        try:
            processes = open_stream(width, fps)
            stream_error[0] = ""
        except Fail as e:
            stream_error[0] = str(e)
            raise
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace;boundary=ffmpeg")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while chunk := processes[1].stdout.read1(65536):
                self.wfile.write(chunk)
        except OSError:
            pass  # viewer went away
        finally:
            stop(processes)
            for p in processes:
                p.wait()

    def handle_request(self):
        try:
            url = urlsplit(self.path)
            if url.path == "/health":
                return self.send(200, b'{"ok":true}')
            if not authorized(self.headers.get("Authorization", "")):
                return self.send(401, b"Login diperlukan", "text/plain",
                                 [("WWW-Authenticate", 'Basic realm="Homedroid-ctrl"')])
            route = (self.command, url.path)
            if route == ("GET", "/"):
                return self.send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            if route == ("GET", "/stream"):
                return self.stream(parse_qs(url.query))
            if route == ("GET", "/api/state"):
                streaming = any(p.poll() is None for p in viewer[:1])
                return self.send(200, json.dumps({"adb": adb_state(), "streaming": streaming, "error": stream_error[0]}).encode())
            if route == ("POST", "/api/input"):
                # Browsers resend Basic auth cross-site; a custom header cannot be sent cross-site.
                if self.headers.get("X-Ctrl") != "1":
                    raise Fail(403, "Header X-Ctrl: 1 wajib")
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(size)) if 0 < size <= 2048 else None
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    raise Fail(400, "Body harus objek JSON, maksimal 2 KB")
                send_input(body)
                return self.send(200, b'{"ok":true}')
            raise Fail(404, "Tidak ada endpoint itu")
        except Fail as e:
            self.send(e.status, json.dumps({"error": str(e)}).encode())

    do_GET = do_POST = handle_request


if __name__ == "__main__":
    if len(TOKEN) < 16:
        sys.exit("CTRL_TOKEN wajib diisi, minimal 16 karakter")
    # Stop adb from also claiming port 5555 as "emulator-5554".
    os.environ["ADB_LOCAL_TRANSPORT_MAX_PORT"] = "5554"
    try:
        subprocess.run(["adb", "start-server"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        sys.exit("adb/ffmpeg tidak siap (build command: apk add android-tools ffmpeg): %s" % e)
    address = (os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", "8787")))
    print("Homedroid-ctrl di %s:%d" % address, flush=True)
    ThreadingHTTPServer(address, Handler).serve_forever()
