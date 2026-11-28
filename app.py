#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
محمّل الوسائط — local media downloader web app.

A tiny local web app (standard library only) that wraps yt-dlp and gallery-dl:
paste a link, pick video quality / audio only / images, queue whole playlists,
watch progress, and download the finished files from any device on the same Wi-Fi.

Run:
    python app.py                 # http://127.0.0.1:8756
    python app.py --port 9000 --host 0.0.0.0
"""

import argparse
import json
import mimetypes
import os
import platform
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_VERSION = "1.1.0"
BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web" if (BASE_DIR / "web" / "index.html").exists() else BASE_DIR
COOKIES_FILE = BASE_DIR / "cookies.txt"

# Termux (Android): the app lives in private app storage, so downloads go to
# shared storage instead — that is where the tablet's Files app can see them.
# termux-setup-storage creates ~/storage/downloads -> /sdcard/Download.
IS_TERMUX = "com.termux" in os.environ.get("PREFIX", "")


def default_downloads_dir():
    env = os.environ.get("MEDIA_DOWNLOADER_DIR")
    if env:
        return Path(env).expanduser()
    if IS_TERMUX:
        shared = Path.home() / "storage" / "downloads"
        if shared.exists():
            return shared / "media-downloader"
    return BASE_DIR / "downloads"


DOWNLOADS_DIR = default_downloads_dir()


def install_hint(tool):
    if IS_TERMUX:
        return "ثبّته: bash install-termux.sh"
    if platform.system() == "Windows":
        return "شغّل start.bat أو: pip install " + tool
    return "شغّل start.sh أو: pip install " + tool

MAX_WORKERS = 1   # one job at a time keeps filenames from colliding
MAX_PLAYLIST_ITEMS = 300

JOBS = {}
JOBS_LOCK = threading.Lock()
JOB_QUEUE = queue.Queue()

VERBOSE = False


def log(*args):
    print(*args, flush=True)


# --------------------------------------------------------------------------
# tool discovery
# --------------------------------------------------------------------------

def _local_bin(name):
    for cand in (BASE_DIR / name, BASE_DIR / (name + ".exe"),
                 BASE_DIR / "bin" / name, BASE_DIR / "bin" / (name + ".exe")):
        if cand.exists():
            return str(cand)
    return None


def find_tool(name, module):
    """Return an argv prefix for yt-dlp / gallery-dl, or None."""
    local = _local_bin(name)
    if local:
        return [local]
    found = shutil.which(name)
    if found:
        return [found]
    try:
        r = subprocess.run([sys.executable, "-c", "import " + module],
                           capture_output=True, timeout=30)
        if r.returncode == 0:
            return [sys.executable, "-m", module]
    except Exception:
        pass
    return None


YTDLP = find_tool("yt-dlp", "yt_dlp")
GALLERYDL = find_tool("gallery-dl", "gallery_dl")


def find_ffmpeg():
    local = _local_bin("ffmpeg")
    if local:
        return local
    return shutil.which("ffmpeg")


FFMPEG = find_ffmpeg()


def tool_versions():
    def ver(cmd, args=("--version",)):
        if not cmd:
            return None
        try:
            out = subprocess.run(cmd + list(args), capture_output=True, text=True,
                                 timeout=30).stdout.strip().splitlines()
            return out[0].strip() if out else "?"
        except Exception:
            return None

    yt = ver(YTDLP)
    gd = ver(GALLERYDL)
    ff = None
    if FFMPEG:
        try:
            first = subprocess.run([FFMPEG, "-version"], capture_output=True, text=True,
                                   timeout=30).stdout.splitlines()[0]
            m = re.search(r"version\s+(\S+)", first)
            ff = m.group(1) if m else first
        except Exception:
            ff = "?"
    return {"yt_dlp": yt, "gallery_dl": gd, "ffmpeg": ff}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def lan_urls(port):
    urls = []
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                urls.append("http://%s:%d" % (ip, port))
    except Exception:
        pass
    if not urls:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            urls.append("http://%s:%d" % (s.getsockname()[0], port))
            s.close()
        except Exception:
            pass
    return urls


def human_size(n):
    try:
        n = float(n)
    except Exception:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return ""


def safe_name(name):
    return re.sub(r"[\\/:*?\"<>|]+", "_", name).strip() or "file"


def is_probably_image_url(url):
    path = urllib.parse.urlparse(url).path.lower()
    return path.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"))


# --------------------------------------------------------------------------
# probing a link
# --------------------------------------------------------------------------

def probe(url):
    """Ask yt-dlp what this link is: a single video or a playlist."""
    if not YTDLP:
        raise RuntimeError("yt-dlp غير مثبّت. " + install_hint("yt-dlp"))

    cmd = list(YTDLP) + [
        "-J", "--no-warnings", "--no-color", "--flat-playlist",
        "--playlist-end", str(MAX_PLAYLIST_ITEMS),
        "--socket-timeout", "20",
    ]
    if COOKIES_FILE.exists():
        cmd += ["--cookies", str(COOKIES_FILE)]
    cmd.append(url)

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = err[-1] if err else "تعذر قراءة الرابط"
        raise RuntimeError(msg.replace("ERROR: ", ""))

    data = json.loads(proc.stdout)
    kind = data.get("_type")

    if kind in ("playlist", "multi_video"):
        entries = []
        for i, e in enumerate(data.get("entries") or [], 1):
            if not e:
                continue
            entries.append({
                "index": i,
                "title": e.get("title") or e.get("id") or ("عنصر %d" % i),
                "url": e.get("webpage_url") or e.get("url") or "",
                "duration": e.get("duration"),
                "thumbnail": e.get("thumbnails", [{}])[-1].get("url") if e.get("thumbnails") else None,
            })
        return {
            "kind": "playlist",
            "title": data.get("title") or "قائمة تشغيل",
            "uploader": data.get("uploader") or data.get("channel") or "",
            "count": data.get("playlist_count") or len(entries),
            "thumbnail": entries[0]["thumbnail"] if entries else None,
            "entries": entries,
            "webpage_url": data.get("webpage_url") or url,
        }

    heights = []
    has_audio = False
    for f in data.get("formats") or []:
        if f.get("vcodec") not in (None, "none") and f.get("height"):
            heights.append(int(f["height"]))
        if f.get("acodec") not in (None, "none"):
            has_audio = True
    heights = sorted(set(heights), reverse=True)

    return {
        "kind": "video",
        "title": data.get("title") or "فيديو",
        "uploader": data.get("uploader") or data.get("channel") or "",
        "duration": data.get("duration"),
        "thumbnail": data.get("thumbnail"),
        "webpage_url": data.get("webpage_url") or url,
        "heights": heights,
        "has_audio": has_audio,
        "extractor": data.get("extractor_key") or "",
        "count": 1,
    }


# --------------------------------------------------------------------------
# jobs
# --------------------------------------------------------------------------

def new_job(payload):
    job = {
        "id": uuid.uuid4().hex[:12],
        "url": payload["url"],
        "mode": payload.get("mode", "video"),
        "quality": str(payload.get("quality", "best")),
        "audio_format": payload.get("audio_format", "mp3"),
        "cookies_browser": payload.get("cookies_browser") or "",
        "playlist_items": payload.get("playlist_items") or "",
        "item_index": None,
        "item_count": None,
        "title": payload.get("title") or payload["url"],
        "status": "queued",
        "progress": 0.0,
        "speed": "",
        "eta": "",
        "file": None,
        "files": [],
        "error": None,
        "warning": None,
        "direct": bool(payload.get("direct")),
        "created": time.time(),
        "started": None,
        "finished": None,
        "count_done": 0,
        "canceled": False,
        "proc": None,
    }
    with JOBS_LOCK:
        JOBS[job["id"]] = job
    JOB_QUEUE.put(job["id"])
    return job["id"]


def update(job_id, **kw):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(kw)


def public_job(j):
    return {k: v for k, v in j.items() if k not in ("proc",)}


MODE_DIRS = {"video": "video", "audio": "audio", "images": "images"}


def out_dir_for(mode):
    d = DOWNLOADS_DIR / MODE_DIRS.get(mode, "other")
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_command(job):
    mode = job["mode"]
    if mode == "images":
        return build_gallery_command(job)
    return build_ytdlp_command(job)


def build_gallery_command(job):
    if not GALLERYDL:
        raise RuntimeError("gallery-dl غير مثبّت. " + install_hint("gallery-dl"))
    cmd = list(GALLERYDL) + [
        "-d", str(out_dir_for("images")),
        "--no-mtime",
        "--retries", "2",
        "--http-timeout", "20",
    ]
    if COOKIES_FILE.exists():
        cmd += ["--cookies", str(COOKIES_FILE)]
    cmd.append(job["url"])
    return cmd


def build_ytdlp_command(job):
    if not YTDLP:
        raise RuntimeError("yt-dlp غير مثبّت. " + install_hint("yt-dlp"))

    mode = job["mode"]
    q = job["quality"]

    cmd = list(YTDLP) + [
        "--no-warnings", "--newline", "--no-color", "--no-mtime",
        "--retries", "5", "--fragment-retries", "10",
        "--concurrent-fragments", "4",
        "--socket-timeout", "20",
        "--progress-template",
        "download:__P__%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s|"
        "%(info.playlist_index)s|%(info.n_entries)s",
    ]

    if COOKIES_FILE.exists():
        cmd += ["--cookies", str(COOKIES_FILE)]
    if job.get("cookies_browser"):
        cmd += ["--cookies-from-browser", job["cookies_browser"]]
    if FFMPEG:
        cmd += ["--ffmpeg-location", str(Path(FFMPEG).parent) if os.path.sep in FFMPEG else FFMPEG]

    if mode == "audio":
        if not FFMPEG:
            raise RuntimeError("تحويل الصوت لـ mp3 محتاج ffmpeg. ثبّته الأول (شوف README).")
        fmt = job.get("audio_format") or "mp3"
        cmd += ["-f", "ba/b", "-x", "--audio-format", fmt, "--audio-quality", "0",
                "--embed-metadata"]
    else:
        if q and q != "best" and q.isdigit():
            h = q
            if FFMPEG:
                cmd += ["-f", "bv*[height<=%s]+ba/b[height<=%s]/bv*+ba/b" % (h, h)]
            else:
                cmd += ["-f", "b[height<=%s]/b" % h]
        else:
            cmd += ["-f", "bv*+ba/b"] if FFMPEG else ["-f", "b"]
        if FFMPEG:
            cmd += ["--merge-output-format", "mp4"]

    dest = out_dir_for(mode)
    if job.get("playlist_items"):
        cmd += ["--yes-playlist", "--playlist-items", job["playlist_items"],
                "-o", str(dest / "%(playlist_title,playlist_id|playlist)s" /
                          "%(playlist_index&{} - |)s%(title).90s [%(id)s].%(ext)s")]
    else:
        cmd += ["--no-playlist", "-o", str(dest / "%(title).90s [%(id)s].%(ext)s")]

    cmd.append(job["url"])
    return cmd


PROGRESS_RE = re.compile(r"^__P__\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*$")
DEST_RE = re.compile(r"^\[download\] Destination: (.+)$")
MERGE_RE = re.compile(r"^\[Merger\] Merging formats into \"(.+)\"$")
AUDIO_RE = re.compile(r"^\[ExtractAudio\] Destination: (.+)$")
ALREADY_RE = re.compile(r"^\[download\] (.+) has already been downloaded$")


def run_job(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        if job["canceled"]:
            job.update(status="canceled", finished=time.time())
            return
        job.update(status="running", started=time.time())

    if job.get("direct"):
        try:
            run_direct_image(job_id)
        except Exception as exc:
            update(job_id, status="error", error=str(exc), finished=time.time())
        return

    try:
        cmd = build_command(job)
    except Exception as exc:
        update(job_id, status="error", error=str(exc), finished=time.time())
        return

    log("[job %s] %s" % (job_id, " ".join('"%s"' % c if " " in c else c for c in cmd)))

    try:
        proc = subprocess.Popen(cmd, cwd=str(BASE_DIR), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", bufsize=1)
    except Exception as exc:
        update(job_id, status="error", error=str(exc), finished=time.time())
        return

    with JOBS_LOCK:
        JOBS[job_id]["proc"] = proc

    files, errors = [], []
    image_count = 0
    last_output = [time.time()]
    stop_watch = threading.Event()

    def watchdog():
        """Kill a download that goes silent for 4 minutes (site stalls, endless 429 retries)."""
        while not stop_watch.wait(5):
            if time.time() - last_output[0] > 240:
                try:
                    proc.terminate()
                except Exception:
                    pass
                return

    threading.Thread(target=watchdog, daemon=True).start()

    for raw in proc.stdout:
        last_output[0] = time.time()
        line = raw.rstrip("\r\n")
        if VERBOSE:
            log("   " + line)
        m = PROGRESS_RE.match(line)
        if m:
            pct, speed, eta = m.group(1), m.group(2), m.group(3)
            idx, total = m.group(4), m.group(5)
            try:
                p = float(pct.replace("%", "").strip())
            except Exception:
                p = None
            extra = {}
            if idx and idx.isdigit():
                extra["item_index"] = int(idx)
            if total and total.isdigit():
                extra["item_count"] = int(total)
            update(job_id, progress=p if p is not None else 0.0,
                   speed="" if speed in ("Unknown B/s", "N/A") else speed,
                   eta="" if eta in ("Unknown", "N/A") else eta, **extra)
            continue
        m = DEST_RE.match(line) or MERGE_RE.match(line) or AUDIO_RE.match(line) or ALREADY_RE.match(line)
        if m:
            path = m.group(1).strip()
            if path not in files:
                files.append(path)
            update(job_id, file=path, files=list(files))
            continue
        if line.startswith("# "):          # gallery-dl: one downloaded file
            image_count += 1
            path = line[2:].strip()
            if path not in files:
                files.append(path)
            update(job_id, count_done=image_count, files=list(files), file=path)
            continue
        if line.startswith("ERROR:"):
            errors.append(line.replace("ERROR:", "").strip())
            continue
        low = line.lower()
        if ("[error]" in low or ": error:" in low or low.startswith("error")) and len(line) < 400:
            errors.append(re.sub(r"^\[?[a-z0-9_.-]+\]?\s*", "", line.strip()))

    code = proc.wait()
    stop_watch.set()

    if job.get("canceled"):
        update(job_id, status="canceled", finished=time.time())
        return

    # gallery-dl cannot handle a plain image link: fetch the file ourselves
    if code != 0 and job["mode"] == "images" and \
            any("unsupported url" in e.lower() for e in errors):
        try:
            update(job_id, direct=True)
            run_direct_image(job_id)
            return
        except Exception as exc:
            update(job_id, status="error", error=str(exc), finished=time.time())
            return

    # nothing named in the log: take whatever landed in this job's own folder
    if code == 0 and not files:
        start = (job.get("started") or time.time()) - 3
        folder = out_dir_for(job["mode"])
        try:
            for p in folder.rglob("*"):
                if p.is_file() and p.stat().st_mtime >= start and not p.name.endswith((".part", ".ytdl")):
                    files.append(str(p))
        except Exception:
            pass

    if code != 0 and not files:
        msg = errors[-1] if errors else ("فشل التحميل (كود %s)" % code)
        update(job_id, status="error", error=msg, finished=time.time())
        return

    warn = None
    if code != 0:
        warn = errors[-1] if errors else "الموقع رفض جزء من الطلب، لكن اللي نزل تمام."

    update(job_id, status="done", progress=100.0, files=list(files),
           file=files[-1] if files else None, speed="", eta="",
           finished=time.time(), error=None, warning=warn)


def run_direct_image(job_id):
    """Plain HTTP download for a direct image link (gallery-dl needs a supported site)."""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        return
    url = job["url"]
    dest_dir = out_dir_for("images")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (MediaDownloader)"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
        if not ctype.startswith("image/"):
            raise RuntimeError("الرابط ده مش صورة (%s)" % (ctype or "نوع غير معروف"))
        total = int(resp.headers.get("Content-Length") or 0)
        name = os.path.basename(urllib.parse.urlparse(resp.geturl()).path) or "image"
        if not os.path.splitext(name)[1]:
            name += mimetypes.guess_extension(ctype) or ".jpg"
        path = dest_dir / safe_name(name)
        if path.exists():
            stem, ext = os.path.splitext(path.name)
            path = path.with_name("%s-%s%s" % (stem, uuid.uuid4().hex[:6], ext))
        done = 0
        with open(path, "wb") as fh:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                update(job_id, progress=(done * 100.0 / total) if total else 0.0)
    update(job_id, status="done", progress=100.0, file=str(path), files=[str(path)],
           finished=time.time(), error=None)


def worker_loop():
    while True:
        job_id = JOB_QUEUE.get()
        try:
            run_job(job_id)
        except Exception:
            log(traceback.format_exc())
            update(job_id, status="error", error="خطأ داخلي", finished=time.time())
        finally:
            JOB_QUEUE.task_done()


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "MediaDownloader/" + APP_VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if VERBOSE:
            log("%s - %s" % (self.address_string(), fmt % args))

    # ---- helpers -------------------------------------------------------
    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, text, status=200, ctype="text/plain; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8") or "{}")

    # ---- routes --------------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        try:
            if path in ("/", "/index.html"):
                return self.serve_index()
            if path == "/api/status":
                return self.send_json(self.status_payload())
            if path == "/api/jobs":
                with JOBS_LOCK:
                    jobs = sorted((public_job(j) for j in JOBS.values()),
                                  key=lambda j: j["created"], reverse=True)
                return self.send_json({"jobs": jobs[:100]})
            if path == "/api/files":
                return self.send_json({"files": self.list_files()})
            if path.startswith("/files/"):
                return self.serve_file(path[len("/files/"):])
            return self.send_text("not found", 404)
        except BrokenPipeError:
            pass
        except Exception as exc:
            log(traceback.format_exc())
            try:
                self.send_json({"error": str(exc)}, 500)
            except Exception:
                pass

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            body = self.read_json()
        except Exception:
            return self.send_json({"error": "طلب غير صالح"}, 400)

        try:
            if path == "/api/info":
                url = (body.get("url") or "").strip()
                if not url:
                    return self.send_json({"error": "اكتب رابط الأول"}, 400)
                if not re.match(r"^https?://", url):
                    url = "https://" + url
                info = probe(url)
                return self.send_json(info)

            if path == "/api/download":
                return self.start_download(body)

            if path == "/api/job/cancel":
                jid = body.get("id")
                with JOBS_LOCK:
                    job = JOBS.get(jid)
                    if job:
                        job["canceled"] = True
                        proc = job.get("proc")
                if proc:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                return self.send_json({"ok": True})

            if path == "/api/jobs/clear":
                with JOBS_LOCK:
                    for jid in [k for k, j in JOBS.items()
                                if j["status"] in ("done", "error", "canceled")]:
                        JOBS.pop(jid, None)
                return self.send_json({"ok": True})

            if path == "/api/files/delete":
                name = body.get("name") or ""
                target = (DOWNLOADS_DIR / name).resolve()
                if str(target).startswith(str(DOWNLOADS_DIR.resolve())) and target.is_file():
                    target.unlink()
                    return self.send_json({"ok": True})
                return self.send_json({"error": "الملف غير موجود"}, 404)

            if path == "/api/open-folder":
                opened = False
                try:
                    if platform.system() == "Windows":
                        os.startfile(str(DOWNLOADS_DIR))   # noqa
                        opened = True
                    elif platform.system() == "Darwin":
                        subprocess.Popen(["open", str(DOWNLOADS_DIR)])
                        opened = True
                    elif IS_TERMUX:
                        opened = False   # shared storage: open it from the Files app
                    elif shutil.which("xdg-open"):
                        subprocess.Popen(["xdg-open", str(DOWNLOADS_DIR)])
                        opened = True
                except Exception:
                    opened = False
                return self.send_json({"ok": True, "opened": opened})

            return self.send_text("not found", 404)
        except RuntimeError as exc:
            return self.send_json({"error": str(exc)}, 400)
        except subprocess.TimeoutExpired:
            return self.send_json({"error": "الموقع اتأخر في الرد، جرّب تاني"}, 504)
        except Exception as exc:
            log(traceback.format_exc())
            return self.send_json({"error": str(exc)}, 500)

    # ---- concrete handlers --------------------------------------------
    def status_payload(self):
        return {
            "version": APP_VERSION,
            "platform": platform.system(),
            "is_termux": IS_TERMUX,
            "versions": tool_versions(),
            "downloads_dir": str(DOWNLOADS_DIR),
            "cookies_file": COOKIES_FILE.exists(),
            "lan_urls": lan_urls(self.server.server_port),
            "queue": JOB_QUEUE.qsize(),
        }

    def start_download(self, body):
        mode = body.get("mode") or "video"
        quality = str(body.get("quality") or "best")
        playlist_items = (body.get("playlist_items") or "").strip()
        items = body.get("items") or []
        if items and not playlist_items:      # older clients: list of urls
            playlist_items = ""

        if items and not body.get("url"):
            created = []
            for it in items[:MAX_PLAYLIST_ITEMS]:
                url = it.get("url") if isinstance(it, dict) else it
                if not url:
                    continue
                created.append(new_job({"url": url, "mode": mode, "quality": quality,
                                        "title": (it.get("title") if isinstance(it, dict) else None) or url}))
            if not created:
                return self.send_json({"error": "مفيش عناصر محددة"}, 400)
            return self.send_json({"ok": True, "jobs": created})

        url = (body.get("url") or "").strip()
        if not url:
            return self.send_json({"error": "اكتب رابط الأول"}, 400)
        if mode == "images" and not GALLERYDL and not is_probably_image_url(url):
            return self.send_json({"error": "تحميل الصور محتاج gallery-dl (شوف README)"}, 400)

        jid = new_job({
            "url": url, "mode": mode, "quality": quality,
            "direct": mode == "images" and is_probably_image_url(url),
            "audio_format": body.get("audio_format") or "mp3",
            "cookies_browser": body.get("cookies_browser") or "",
            "playlist_items": playlist_items,
            "title": body.get("title") or url,
        })
        return self.send_json({"ok": True, "jobs": [jid]})

    def list_files(self):
        out = []
        if not DOWNLOADS_DIR.exists():
            return out
        for p in sorted(DOWNLOADS_DIR.rglob("*"), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
            if not p.is_file() or p.name.endswith((".part", ".ytdl", ".tmp")):
                continue
            try:
                st = p.stat()
            except Exception:
                continue
            rel = p.relative_to(DOWNLOADS_DIR).as_posix()
            out.append({
                "name": rel,
                "size": st.st_size,
                "size_h": human_size(st.st_size),
                "mtime": st.st_mtime,
                "ext": p.suffix.lower().lstrip("."),
                "url": "/files/" + urllib.parse.quote(rel),
            })
            if len(out) >= 300:
                break
        return out

    def serve_index(self):
        idx = WEB_DIR / "index.html"
        if not idx.exists():
            return self.send_text("web/index.html مش موجود", 500)
        data = idx.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def serve_file(self, rel):
        target = (DOWNLOADS_DIR / rel).resolve()
        if not str(target).startswith(str(DOWNLOADS_DIR.resolve())) or not target.is_file():
            return self.send_text("not found", 404)

        size = target.stat().st_size
        ctype = "application/octet-stream"
        guessed = mimetypes.guess_type(target.name)[0]
        if guessed:
            ctype = guessed

        rng = self.headers.get("Range")
        start, end = 0, size - 1
        status = 200
        if rng and rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
                status = 206

        length = max(0, end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Disposition",
                         "attachment; filename*=UTF-8''%s" % urllib.parse.quote(target.name))
        self.end_headers()
        with open(target, "rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(262144, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


def main():
    global VERBOSE
    ap = argparse.ArgumentParser(description="محمّل الوسائط — local media downloader")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 lets your tablet reach it on the same Wi-Fi")
    ap.add_argument("--port", type=int, default=8756)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    VERBOSE = args.verbose

    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

    for _ in range(MAX_WORKERS):
        threading.Thread(target=worker_loop, daemon=True).start()

    versions = tool_versions()
    print("=" * 58)
    print("  محمّل الوسائط %s" % APP_VERSION)
    print("=" * 58)
    print("  yt-dlp     : %s" % (versions["yt_dlp"] or "غير مثبّت ✗"))
    print("  gallery-dl : %s" % (versions["gallery_dl"] or "غير مثبّت (الصور فقط)"))
    print("  ffmpeg     : %s" % (versions["ffmpeg"] or "غير مثبّت ✗ (مطلوب للدمج و mp3)"))
    print("  التحميلات  : %s" % DOWNLOADS_DIR)
    print("-" * 58)
    print("  افتح هنا     : http://127.0.0.1:%d" % args.port)
    for u in lan_urls(args.port):
        print("  من جهاز تاني : %s" % u)
    if IS_TERMUX:
        print("  الملفات بتنزل في مجلد Download/media-downloader — تلاقيها من مدير الملفات")
    print("-" * 58)
    print("  سيب الشاشة دي مفتوحة. للإغلاق: Ctrl+C")
    print()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nقفلت. باي 👋")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
