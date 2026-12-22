"""Homedroid-ctrl: one web gallery for every photo and video on the phone. Python stdlib + ffmpeg."""
import base64, glob, hashlib, hmac, json, mimetypes, os, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TOKEN = os.environ.get("CTRL_TOKEN", "")
HERE = Path(__file__).parent
CACHE = HERE / ".thumbs"
PHOTO = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO = {".mp4", ".mkv", ".webm", ".3gp", ".mov"}
PAGE = 60
encoders = threading.Semaphore(2)  # more parallel ffmpeg would not fit in 2 GB
scan_lock = threading.Lock()
cache = {"at": 0.0, "items": []}


def roots():
    """Internal storage and SD cards, as Homedroid binds them into Alpine."""
    found = os.environ.get("MEDIA_DIRS", "").split(":") if os.environ.get("MEDIA_DIRS") else \
        ["/storage/emulated/0", *glob.glob("/storage/????-????")]
    return [os.path.realpath(d) for d in found if os.path.isdir(d)]


def scan(force=False):
    """Newest first: (mtime, path, is_video). Kept for a minute so scrolling does not rescan."""
    with scan_lock:
        if force or time.monotonic() - cache["at"] > 60 or not cache["items"]:
            items = []
            for root in roots():
                for folder, dirs, files in os.walk(root):
                    dirs[:] = [d for d in dirs if not d.startswith(".") and not (d == "data" and folder.endswith("/Android"))]
                    for name in files:
                        ext = os.path.splitext(name)[1].lower()
                        if name.startswith(".") or ext not in PHOTO | VIDEO:
                            continue
                        path = os.path.join(folder, name)
                        try:
                            items.append((os.stat(path).st_mtime, path, ext in VIDEO))
                        except OSError:
                            pass
            items.sort(reverse=True)
            cache.update(at=time.monotonic(), items=items)
        return cache["items"]


def media_path(value):
    """Only media files inside a storage root may be read, whatever the request says."""
    path = os.path.realpath(value)
    inside = any(path.startswith(r + os.sep) for r in roots())
    if not inside or os.path.splitext(path)[1].lower() not in PHOTO | VIDEO or not os.path.isfile(path):
        return None
    return path


def thumb_file(path):
    st = os.stat(path)
    key = hashlib.sha1(("%s|%s|%s" % (path, st.st_mtime_ns, st.st_size)).encode(errors="surrogateescape")).hexdigest()
    return CACHE / (key + ".jpg")


def delete(values):
    """Permanently delete media files. Returns the requested paths that are now gone."""
    done = []
    for value in values:
        path = media_path(value) if isinstance(value, str) and "\0" not in value else None
        if not path:
            continue
        try:
            thumb = thumb_file(path)
            os.remove(path)
            thumb.unlink(missing_ok=True)  # no preview of a deleted file stays behind
            done.append(value)
        except OSError:
            pass  # e.g. SD card that Android 8.1 does not let apps write to
    with scan_lock:
        cache["items"] = []  # forces the next listing to rescan
    return done


def thumbnail(path):
    """A 240px square JPEG, cached on disk. An empty file remembers a failure."""
    out = thumb_file(path)
    with encoders:
        if not out.exists():
            CACHE.mkdir(exist_ok=True)
            tmp = out.with_name(out.stem + ".tmp.jpg")
            video = os.path.splitext(path)[1].lower() in VIDEO
            # Videos: try one second in, then the first frame for very short clips.
            attempts = (["-ss", "1"], []) if video else (["-f", "image2", "-pattern_type", "none"],)
            for before in attempts:
                try:
                    subprocess.run(["ffmpeg", "-v", "error", "-y", "-threads", "1", "-protocol_whitelist", "file", *before,
                                    "-i", path, "-frames:v", "1", "-vf",
                                    "scale=240:240:force_original_aspect_ratio=increase,crop=240:240", str(tmp)],
                                   stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                except subprocess.TimeoutExpired:
                    pass
                if tmp.exists() and tmp.stat().st_size:
                    break
            if tmp.exists():
                tmp.replace(out)
            else:
                out.touch()
    return out.read_bytes()


def parse_range(header, size):
    """(start, end) for a single 'bytes=' range, or None to send the whole file."""
    try:
        unit, _, spec = header.partition("=")
        first, _, last = spec.partition("-")
        if unit != "bytes":
            return None
        start = int(first) if first else max(0, size - int(last))
        end = min(int(last), size - 1) if first and last else size - 1
    except ValueError:
        return None
    return (start, end) if 0 <= start <= end else None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20

    def head(self, status, ctype, length, extra=()):
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(length)), ("X-Frame-Options", "DENY"),
                     ("X-Content-Type-Options", "nosniff"), *extra):
            self.send_header(k, v)
        self.end_headers()

    def send(self, status, data, ctype="application/json", extra=()):
        self.head(status, ctype, len(data), extra)
        self.wfile.write(data)

    def send_file(self, path):
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            span = parse_range(self.headers.get("Range", ""), size)
            start, end = span or (0, size - 1)
            extra = [("Accept-Ranges", "bytes"), ("Cache-Control", "private, max-age=3600")]
            if span:
                extra.append(("Content-Range", "bytes %d-%d/%d" % (start, end, size)))
            left = end - start + 1
            self.head(206 if span else 200, mimetypes.guess_type(path)[0] or "application/octet-stream", left, extra)
            f.seek(start)
            while left > 0 and (chunk := f.read(min(65536, left))):
                self.wfile.write(chunk)
                left -= len(chunk)

    def authorized(self):
        try:
            password = base64.b64decode(self.headers.get("Authorization", "").removeprefix("Basic "),
                                        validate=True).split(b":", 1)[1]
        except (ValueError, IndexError):
            password = b""
        if hmac.compare_digest(password, TOKEN.encode()):
            return True
        self.send(401, b"Login diperlukan", "text/plain", [("WWW-Authenticate", 'Basic realm="Homedroid-ctrl"')])
        return False

    def do_POST(self):
        self.close_connection = True  # an unread body must not be parsed as the next request
        if not self.authorized():
            return
        # Browsers resend Basic auth cross-site; a custom header cannot be sent cross-site.
        if self.path != "/api/delete" or self.headers.get("X-Ctrl") != "1":
            return self.send(403, b'{"error":"Ditolak"}')
        try:
            size = int(self.headers.get("Content-Length") or 0)
            paths = json.loads(self.rfile.read(size))["paths"] if 0 < size <= 512 * 1024 else None
        except (ValueError, KeyError, TypeError):
            paths = None
        if not isinstance(paths, list):
            return self.send(400, b'{"error":"Permintaan tidak valid"}')
        self.send(200, json.dumps({"deleted": delete(paths)}).encode())

    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query, errors="surrogateescape")
        arg = lambda name: query.get(name, [""])[0]
        try:
            if url.path == "/health":
                return self.send(200, b'{"ok":true}')
            if not self.authorized():
                return
            if url.path == "/":
                return self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/list":
                kind, offset = arg("type"), arg("offset")
                offset = int(offset) if offset.isdigit() else 0
                items = [i for i in scan(arg("refresh") == "1") if kind not in ("photo", "video") or i[2] == (kind == "video")]
                page = [{"p": p, "video": v, "time": int(m)} for m, p, v in items[offset:offset + PAGE]]
                return self.send(200, json.dumps({"total": len(items), "items": page, "storage": bool(roots())}).encode())
            if url.path in ("/file", "/thumb"):
                path = media_path(arg("p"))
                if not path:
                    return self.send(404, b'{"error":"File tidak ditemukan"}')
                if url.path == "/file":
                    return self.send_file(path)
                data = thumbnail(path)
                return self.send(200 if data else 404, data, "image/jpeg", [("Cache-Control", "private, max-age=86400")])
            self.send(404, b'{"error":"Tidak ada"}')
        except OSError:
            self.close_connection = True  # viewer went away, or the file vanished mid-read


if __name__ == "__main__":
    if len(TOKEN) < 16:
        sys.exit("CTRL_TOKEN wajib diisi, minimal 16 karakter")
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, check=True)
    except (OSError, subprocess.SubprocessError):
        sys.exit("ffmpeg tidak ada (build command: apk add --no-cache ffmpeg)")
    address = (os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", "8787")))
    print("Galeri di %s:%d, folder: %s" % (*address, roots() or "TIDAK ADA (cek izin Storage)"), flush=True)
    ThreadingHTTPServer(address, Handler).serve_forever()
