"""Media Converter: Flask backend wrapping yt-dlp for YouTube, Facebook, and TikTok.

Run:  .venv\\Scripts\\python app.py   then open http://127.0.0.1:5000
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import zipfile
from pathlib import Path

from flask import Flask, abort, jsonify, make_response, render_template, request, send_from_directory

from updater import (
    ALLOWED_DOWNLOAD_PREFIX,
    build_windows_updater_script,
    check_for_update,
    is_valid_pe_exe,
)

APP_NAME = "Media Converter"
APP_VERSION = "3.2.0"  # bump together with version.json and GitHub release tags
FROZEN = getattr(sys, "frozen", False)  # running as a PyInstaller .exe
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
# The .exe cannot write next to itself reliably, so it keeps work files in %TEMP%.
DOWNLOAD_DIR = Path(tempfile.gettempdir()) / "media-converter" if FROZEN else BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
JOB_TTL_SECONDS = 60 * 60  # delete finished jobs after 1 hour
DEFAULT_LAN_PORT = 5874

_engine_lock = threading.Lock()
_yt_dlp_mod = None
_ffmpeg_exe: str | None = None


def get_yt_dlp():
    """Lazily import and cache yt_dlp so startup is fast."""
    global _yt_dlp_mod
    if _yt_dlp_mod is None:
        with _engine_lock:
            if _yt_dlp_mod is None:
                import yt_dlp as mod
                _yt_dlp_mod = mod
    return _yt_dlp_mod


def get_ffmpeg() -> str:
    """Lazily resolve and cache the bundled FFmpeg executable path."""
    global _ffmpeg_exe
    if _ffmpeg_exe is None:
        with _engine_lock:
            if _ffmpeg_exe is None:
                import imageio_ffmpeg
                _ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    return _ffmpeg_exe


def warmup_engine() -> None:
    """Preload yt_dlp and FFmpeg path in a background thread after the UI is shown."""
    try:
        get_ffmpeg()
        get_yt_dlp()
    except Exception:
        pass

YOUTUBE_URL = re.compile(r"^https?://([a-z0-9-]+\.)*(youtube\.com|youtu\.be)/", re.I)
FACEBOOK_URL = re.compile(r"^https?://([a-z0-9-]+\.)*(facebook\.com|fb\.watch|fb\.com)/", re.I)
TIKTOK_URL = re.compile(r"^https?://([a-z0-9-]+\.)*tiktok\.com/", re.I)

SETTINGS_DIR = Path(os.environ.get("APPDATA", tempfile.gettempdir())) / "Media Converter" if FROZEN else BASE_DIR
SETTINGS_FILE = SETTINGS_DIR / "settings.json"
COOKIE_BROWSERS = ("firefox", "chrome", "edge", "brave")
COOKIE_SOURCES = ("none", "app", "file") + COOKIE_BROWSERS
APP_COOKIE_FILE = SETTINGS_DIR / "cookies-app.txt"
LEGACY_COOKIE_FILE = SETTINGS_DIR / "youtube-cookies.txt"
DEFAULT_SETTINGS = {"cookie_source": "none", "cookie_file": ""}

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)


class QuietLogger:
    """yt-dlp logger that never writes to stdout/stderr (both are None in a windowed .exe)."""

    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def detect_platform(url: str) -> str | None:
    """Identify supported video platform from URL."""
    u = url.strip()
    if YOUTUBE_URL.match(u):
        return "youtube"
    if FACEBOOK_URL.match(u):
        return "facebook"
    if TIKTOK_URL.match(u):
        return "tiktok"
    return None


def is_supported_url(url: str) -> bool:
    return detect_platform(url) is not None


def active_app_cookie_file() -> Path:
    """Return active app cookie file, migrating legacy youtube-cookies.txt if present."""
    if not APP_COOKIE_FILE.is_file() and LEGACY_COOKIE_FILE.is_file():
        try:
            APP_COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(LEGACY_COOKIE_FILE, APP_COOKIE_FILE)
        except OSError:
            return LEGACY_COOKIE_FILE
    return APP_COOKIE_FILE


def is_local_request() -> bool:
    addr = (request.remote_addr or "").strip()
    return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def get_lan_ip() -> str:
    """Determine the local LAN IPv4 address without sending network traffic."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        return ip or "127.0.0.1"
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class LanServerController:
    """On-demand LAN HTTP server so phones on the same Wi-Fi can open the PWA."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._server = None
        self._thread = None
        self._port = DEFAULT_LAN_PORT

    def is_running(self) -> bool:
        with self._lock:
            return self._server is not None

    def port(self) -> int:
        with self._lock:
            return self._port

    def start(self, preferred_port: int = DEFAULT_LAN_PORT) -> int:
        from werkzeug.serving import make_server
        with self._lock:
            if self._server is not None:
                return self._port
            try:
                server = make_server("0.0.0.0", preferred_port, app, threaded=True)
                actual_port = preferred_port
            except OSError:
                server = make_server("0.0.0.0", 0, app, threaded=True)
                actual_port = server.server_port
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self._server = server
            self._thread = thread
            self._port = actual_port
            return actual_port

    def stop(self) -> None:
        with self._lock:
            server = self._server
            self._server = None
            self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()


lan_controller = LanServerController()


def build_phone_info() -> dict:
    lan_ip = get_lan_ip()
    running = lan_controller.is_running()
    port = lan_controller.port()
    if not running and request.host:
        host_only = request.host.split(":")[0]
        if host_only not in ("127.0.0.1", "localhost"):
            # Already accessed over LAN (e.g. python app.py --lan)
            running = True
            if ":" in request.host:
                try:
                    port = int(request.host.rsplit(":", 1)[1])
                except ValueError:
                    pass
            lan_ip = host_only
    url = f"http://{lan_ip}:{port}"
    qr_svg = ""
    if running:
        import segno
        qr = segno.make(url)
        qr_svg = qr.svg_inline(scale=5, border=2, dark="#1b1d22", light="#ffffff")
    return {
        "lan_ip": lan_ip,
        "port": port,
        "url": url,
        "lan_enabled": running,
        "qr_svg": qr_svg,
        "is_local": is_local_request(),
    }


def load_settings() -> dict:
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    settings = {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}
    if settings["cookie_source"] not in COOKIE_SOURCES:
        settings["cookie_source"] = "none"
    if settings["cookie_source"] == "app" and not active_app_cookie_file().is_file():
        settings["cookie_source"] = "none"  # signed out, or the file was deleted
    return settings


def save_settings(settings: dict) -> None:
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def friendly_error(msg: str, settings: dict, browser_unreadable: bool = False,
                   platforms: set[str] | None = None) -> str:
    """Turn yt-dlp's sign-in and cookie errors into steps the user can follow."""
    signed_in = settings["cookie_source"] != "none"
    platforms = platforms or set()
    lower = msg.lower()

    if browser_unreadable:
        msg = "failed to load cookies: " + msg
    elif any(p in platforms for p in ("facebook", "tiktok")) and (
            "login" in lower or "logged in" in lower or "cookies" in lower
            or "private" in lower or "unavailable" in lower):
        names = " / ".join(p.title() for p in sorted(platforms) if p in ("facebook", "tiktok"))
        return (f"{names} requires sign-in or blocked unauthenticated access for this video. "
                "Export a cookies.txt file while signed in on your browser, then choose it on the Cookies page.")
    elif "confirm your age" in msg or "not a bot" in msg or "members-only" in lower:
        if not signed_in:
            return ("YouTube needs you to be signed in for this video (age-restricted). "
                    "Open Sign in in the menu, or use a cookies.txt file on the Cookies page. "
                    "The YouTube account must be age-verified.")
        if settings["cookie_source"] == "app":
            return ("YouTube still asks for sign-in. Your sign-in may have expired, or the account "
                    "is not age-verified. On the Sign in page, sign out, then sign in again.")
        if settings["cookie_source"] == "file":
            return ("YouTube still asks for sign-in. Your cookies.txt may be expired or from a "
                    "signed-out browser. Sign in to YouTube with an age-verified account, "
                    "then export a fresh cookies.txt file and choose it on the Cookies page.")
        return (f"YouTube still asks for sign-in. Make sure you are signed in to YouTube in "
                f"{settings['cookie_source'].title()} with an age-verified account.")
    if signed_in and settings["cookie_source"] in COOKIE_BROWSERS and (
            "cookie" in lower or "dpapi" in lower or "decrypt" in lower):
        browser = settings["cookie_source"].title()
        if settings["cookie_source"] == "firefox":
            return ("Could not read your sign-in from Firefox. Close Firefox completely and try "
                    "again. If it still fails, use a cookies.txt file on the Cookies page.")
        return (f"{browser} protects its sign-in so this app cannot read it. Use a cookies.txt file "
                f"instead: in {browser}, sign in, export cookies with the "
                "\"Get cookies.txt LOCALLY\" extension, then choose it on the Cookies page.")
    return msg


jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
cancel_events: dict[str, threading.Event] = {}


def update(job_id: str, **fields) -> None:
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id].update(fields)


def ydl_options(fmt: str, out_dir: Path, playlist: bool, hook, pp_hook=None,
                cookie_browser: str | None = None, cookie_file: Path | None = None) -> dict:
    name = "%(playlist_index)03d - %(title)s.%(ext)s" if playlist else "%(title)s.%(ext)s"
    opts = {
        "outtmpl": str(out_dir / name),
        "ffmpeg_location": get_ffmpeg(),
        "noplaylist": not playlist,
        "ignoreerrors": playlist,
        "windowsfilenames": True,
        "trim_file_name": 120,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": QuietLogger(),
        "progress_hooks": [hook],
        "postprocessor_hooks": [pp_hook] if pp_hook else [],
    }
    if cookie_browser:
        opts["cookiesfrombrowser"] = (cookie_browser,)
    elif cookie_file:
        opts["cookiefile"] = str(cookie_file)
    if fmt == "mp3":
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"},
            {"key": "FFmpegMetadata"},
        ]
        opts["postprocessor_args"] = {"extractaudio": ["-af", "volume=-1.5dB"]}
    else:
        opts["format"] = "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b[ext=mp4]/b"
        opts["format_sort"] = ["vcodec:h264", "res", "fps", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
        opts["postprocessors"] = [
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"},
        ]
    return opts


def run_job(job_id: str, urls: list[str], fmt: str, playlist_mode: bool) -> None:
    yt_dlp = get_yt_dlp()
    out_dir = DOWNLOAD_DIR / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    use_playlist = playlist_mode and len(urls) == 1
    platforms = {p for u in urls if (p := detect_platform(u))}

    cancel = cancel_events[job_id]
    settings = load_settings()
    cookie_browser = settings["cookie_source"] if settings["cookie_source"] in COOKIE_BROWSERS else None
    cookie_copy = None
    cookie_src = None
    if settings["cookie_source"] == "file" and settings["cookie_file"]:
        cookie_src = settings["cookie_file"]
    elif settings["cookie_source"] == "app":
        cookie_src = active_app_cookie_file()
    if cookie_src:
        cookie_copy = out_dir / ".cookies.txt"
    auth = {"cookie_browser": cookie_browser, "cookie_file": cookie_copy}

    def check_cancel(_=None):
        if cancel.is_set():
            raise yt_dlp.utils.DownloadCancelled("Cancelled")

    def hook(d):
        check_cancel()
        info = d.get("info_dict") or {}
        fields = {"title": info.get("title") or ""}
        if use_playlist and info.get("playlist_index"):
            fields["index"] = info["playlist_index"]
            fields["total"] = info.get("n_entries") or info.get("playlist_count") or 0
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            fields["percent"] = round(d.get("downloaded_bytes", 0) * 100 / total, 1) if total else 0
            fields["phase"] = "downloading"
        elif d["status"] == "finished":
            fields["percent"] = 100
            fields["phase"] = "converting"
        update(job_id, **fields)

    browser_unreadable = False

    def is_cookie_load_error(e: Exception) -> bool:
        if isinstance(e, yt_dlp.cookies.CookieLoadError):
            return True
        exc_info = getattr(e, "exc_info", None)
        return bool(exc_info) and isinstance(exc_info[1], yt_dlp.cookies.CookieLoadError)

    def run_ydl(target_urls: list[str], playlist: bool) -> None:
        nonlocal auth, browser_unreadable
        try:
            with yt_dlp.YoutubeDL(ydl_options(fmt, out_dir, playlist, hook, check_cancel, **auth)) as ydl:
                ydl.download(target_urls)
        except (yt_dlp.cookies.CookieLoadError, yt_dlp.utils.DownloadError) as e:
            if not (auth["cookie_browser"] and is_cookie_load_error(e)):
                raise
            browser_unreadable = True
            auth = {"cookie_browser": None, "cookie_file": None}
            update(job_id, notes=[f"Could not read your {cookie_browser.title()} sign-in, so this "
                                  "was downloaded without sign-in. Restricted videos need the "
                                  "Sign in page or a cookies.txt file."])
            with yt_dlp.YoutubeDL(ydl_options(fmt, out_dir, playlist, hook, check_cancel, **auth)) as ydl:
                ydl.download(target_urls)

    try:
        if cookie_copy:
            try:
                shutil.copyfile(cookie_src, cookie_copy)
            except OSError:
                raise RuntimeError("Cannot open your saved sign-in. Sign in again on the Sign in "
                                   "page, or choose your cookies.txt again on the Cookies page.")
        if use_playlist:
            run_ydl(urls, True)
        else:
            update(job_id, total=len(urls))
            failed = []
            for i, url in enumerate(urls, 1):
                check_cancel()
                update(job_id, index=i, percent=0)
                try:
                    run_ydl([url], False)
                except yt_dlp.utils.DownloadError as e:
                    if len(urls) == 1:
                        raise
                    failed.append(f"{url}: {e}")
            if failed:
                update(job_id, warnings=failed)

        files = sorted(p.name for p in out_dir.iterdir() if p.suffix.lower() == f".{fmt}")
        if not files:
            raise RuntimeError("Nothing was downloaded. Check the link.")
        check_cancel()
        update(job_id, status="done", files=files, phase="done", percent=100)
    except Exception as e:
        if cancel.is_set():
            update(job_id, status="cancelled")
        else:
            msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
            update(job_id, status="error", error=friendly_error(msg, settings, browser_unreadable, platforms))
    finally:
        if cookie_copy:
            cookie_copy.unlink(missing_ok=True)
        update(job_id, finished_at=time.time())
        cancel_events.pop(job_id, None)
        if cancel.is_set():
            shutil.rmtree(out_dir, ignore_errors=True)


def cleanup_old_jobs() -> None:
    now = time.time()
    with jobs_lock:
        old = [j for j, v in jobs.items() if v.get("finished_at") and now - v["finished_at"] > JOB_TTL_SECONDS]
        for j in old:
            jobs.pop(j)
    for j in old:
        shutil.rmtree(DOWNLOAD_DIR / j, ignore_errors=True)


@app.get("/")
def index():
    return render_template(
        "index.html",
        app_name=APP_NAME,
        version=APP_VERSION,
        cookie_path=str(APP_COOKIE_FILE),
    )


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(
        app.static_folder,
        "manifest.webmanifest",
        mimetype="application/manifest+json",
    )


@app.get("/sw.js")
def service_worker():
    resp = make_response(
        send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
    )
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


_update_dl_lock = threading.Lock()
_update_dl: dict = {
    "status": "idle",
    "percent": 0,
    "downloaded": 0,
    "total": 0,
    "file": "",
    "error": None,
}


def _update_dl_snapshot() -> dict:
    with _update_dl_lock:
        return {
            "status": _update_dl["status"],
            "percent": _update_dl["percent"],
            "downloaded": _update_dl["downloaded"],
            "total": _update_dl["total"],
            "error": _update_dl["error"],
            "can_self_update": FROZEN,
        }


def _set_update_dl(**fields) -> None:
    with _update_dl_lock:
        _update_dl.update(fields)


def _is_allowed_update_download_url(url: str) -> bool:
    if url.startswith(ALLOWED_DOWNLOAD_PREFIX):
        return True
    # Allow local test servers only when running unfrozen in test mode
    if not FROZEN and os.environ.get("MEDIA_CONVERTER_UPDATE_URL") and url.startswith("http://127.0.0.1:"):
        return True
    return False


def _choose_update_dest() -> Path:
    if FROZEN:
        candidate = Path(sys.executable).with_suffix(".exe.new")
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            probe = candidate.with_suffix(".probe")
            probe.write_bytes(b"")
            probe.unlink(missing_ok=True)
            return candidate
        except OSError:
            pass
    return DOWNLOAD_DIR / "Media Converter-update.exe"


def _download_windows_update(url: str, dest_path: Path) -> None:
    tmp_path = dest_path.with_suffix(".tmp")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"Media-Converter/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype:
                raise RuntimeError("Update file is not ready on GitHub yet.")
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except ValueError:
                total = 0
            downloaded = 0
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with tmp_path.open("wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    pct = round(downloaded * 100 / total, 1) if total > 0 else 0
                    _set_update_dl(downloaded=downloaded, total=total, percent=pct)
        if not is_valid_pe_exe(tmp_path):
            raise RuntimeError("Downloaded file is not a valid Windows executable.")
        tmp_path.replace(dest_path)
        _set_update_dl(status="ready", percent=100, file=str(dest_path), error=None)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        _set_update_dl(status="error", error=str(exc))


@app.get("/api/update")
def api_update():
    refresh = request.args.get("refresh", "").lower() in ("1", "true", "yes")
    platform = request.args.get("platform", "windows").lower()
    if platform not in ("windows", "android", "web"):
        platform = "windows"
    info = check_for_update(APP_VERSION, platform=platform, force_refresh=refresh)
    info["can_self_update"] = FROZEN
    return jsonify(info)


@app.get("/api/update/progress")
def api_update_progress():
    if not is_local_request():
        return jsonify(error="Update status is only available on the host PC."), 403
    return jsonify(_update_dl_snapshot())


@app.post("/api/update/download")
def api_update_download():
    if not is_local_request():
        return jsonify(error="Updates can only be downloaded on the host PC."), 403
    if not request.is_json:
        return jsonify(error="Expected JSON."), 415
    data = request.get_json(silent=True) or {}
    url = str(data.get("url") or "").strip()
    if not _is_allowed_update_download_url(url):
        return jsonify(error="Untrusted update download URL."), 400
    with _update_dl_lock:
        if _update_dl["status"] == "downloading":
            return jsonify(_update_dl_snapshot())
        _update_dl.update({"status": "downloading", "percent": 0, "downloaded": 0, "total": 0, "file": "", "error": None})
    dest_path = _choose_update_dest()
    threading.Thread(target=_download_windows_update, args=(url, dest_path), daemon=True).start()
    return jsonify(_update_dl_snapshot())


@app.post("/api/update/install")
def api_update_install():
    if not is_local_request():
        return jsonify(error="Updates can only be installed on the host PC."), 403
    if not FROZEN:
        return jsonify(error="Auto-install is only available in the standalone .exe."), 400
    with _update_dl_lock:
        ready_file = _update_dl.get("file") if _update_dl.get("status") == "ready" else ""
    if not ready_file or not is_valid_pe_exe(Path(ready_file)):
        return jsonify(error="No verified update executable is ready to install."), 400

    bat_path = Path(tempfile.gettempdir()) / "media_converter_update.bat"
    bat_path.write_text(build_windows_updater_script(Path(sys.executable), Path(ready_file)), encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(["cmd.exe", "/d", "/c", str(bat_path)], creationflags=flags, close_fds=True)
    threading.Timer(0.4, lambda: os._exit(0)).start()
    return jsonify(ok=True, status="installing")


@app.get("/api/phone-info")
def api_phone_info():
    return jsonify(build_phone_info())


@app.post("/api/phone-access")
def api_phone_access():
    if not is_local_request():
        return jsonify(error="Phone server controls are only available on the host PC."), 403
    if not request.is_json:
        return jsonify(error="Expected JSON."), 415
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled", False))
    if enabled:
        lan_controller.start()
    else:
        lan_controller.stop()
    return jsonify(build_phone_info())


@app.post("/api/start")
def start():
    update_info = check_for_update(APP_VERSION)
    if update_info.get("force_update"):
        return jsonify(
            error="A required update is available. Please update Media Converter to continue.",
            force_update=True,
            download_url=update_info.get("download_url"),
        ), 426

    data = request.get_json(silent=True) or {}
    fmt = data.get("format")
    mode = data.get("mode")
    urls = [u.strip() for u in re.split(r"[\s,]+", data.get("url", "")) if u.strip()]

    if fmt not in ("mp3", "mp4") or mode not in ("link", "playlist"):
        return jsonify(error="Invalid request."), 400
    if not urls:
        return jsonify(error="Please paste a YouTube, Facebook, or TikTok link."), 400
    bad = [u for u in urls if not is_supported_url(u)]
    if bad:
        return jsonify(error=f"Unsupported link (YouTube, Facebook, and TikTok only): {bad[0]}"), 400
    if mode == "link" and len(urls) > 1:
        return jsonify(error="Single Link tab takes one video. Use the Batch / Playlist tab for multiple links."), 400
    if mode == "playlist" and len(urls) == 1 and "list=" not in urls[0]:
        return jsonify(error="That is not a playlist link (it has no 'list='). "
                             "Paste a YouTube playlist URL, or several video links, one per line."), 400

    cleanup_old_jobs()
    job_id = uuid.uuid4().hex
    with jobs_lock:
        jobs[job_id] = {
            "status": "running",
            "phase": "starting",
            "percent": 0,
            "index": 0,
            "total": 0,
            "title": "",
            "files": [],
            "format": fmt,
        }
    cancel_events[job_id] = threading.Event()
    threading.Thread(target=run_job, args=(job_id, urls, fmt, mode == "playlist"), daemon=True).start()
    return jsonify(job_id=job_id)


@app.get("/api/settings")
def get_settings():
    if not is_local_request():
        return jsonify(local_only=True, cookie_source="none", cookie_file="", app_signed_in=False)
    return jsonify({**load_settings(), "app_signed_in": active_app_cookie_file().is_file()})


@app.post("/api/signout")
def sign_out():
    if not is_local_request():
        return jsonify(error="Sign-out is only available on the host PC."), 403
    if not request.is_json:
        return jsonify(error="Expected JSON."), 415
    APP_COOKIE_FILE.unlink(missing_ok=True)
    LEGACY_COOKIE_FILE.unlink(missing_ok=True)
    settings = load_settings()
    save_settings({"cookie_source": settings["cookie_source"], "cookie_file": settings["cookie_file"]})
    return jsonify({**settings, "app_signed_in": False})


@app.post("/api/settings")
def set_settings():
    if not is_local_request():
        return jsonify(error="Sign-in settings can only be changed on the host PC."), 403
    if not request.is_json:
        return jsonify(error="Expected JSON."), 415
    data = request.get_json(silent=True) or {}
    source = data.get("cookie_source", "none")
    cookie_file = str(data.get("cookie_file", "")).strip().strip('"')
    if source not in COOKIE_SOURCES:
        return jsonify(error="Unknown sign-in option."), 400
    if source == "file" and cookie_file and not Path(cookie_file).is_file():
        return jsonify(error="That cookies.txt file does not exist."), 400
    if source == "app" and not active_app_cookie_file().is_file():
        return jsonify(error="Sign in to YouTube in this app first."), 400
    settings = {"cookie_source": source, "cookie_file": cookie_file}
    save_settings(settings)
    return jsonify(settings)


@app.post("/api/cancel/<job_id>")
def cancel(job_id):
    event = cancel_events.get(job_id)
    if not event:
        abort(404)
    event.set()
    update(job_id, phase="cancelling")
    return jsonify(ok=True)


@app.get("/api/status/<job_id>")
def status(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            abort(404)
        return jsonify(job)


@app.get("/api/file/<job_id>/<path:name>")
def get_file(job_id, name):
    if job_id not in jobs:
        abort(404)
    return send_from_directory(DOWNLOAD_DIR / job_id, name, as_attachment=True)


@app.get("/api/zip/<job_id>")
def get_zip(job_id):
    job = jobs.get(job_id)
    if not job or job["status"] != "done":
        abort(404)
    job_dir = DOWNLOAD_DIR / job_id
    zip_path = job_dir / f"media-{job['format']}.zip"
    if not zip_path.exists():
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as z:
            for name in job["files"]:
                z.write(job_dir / name, name)
    return send_from_directory(job_dir, zip_path.name, as_attachment=True)


if __name__ == "__main__":
    lan_flag = "--lan" in sys.argv[1:]
    host = os.environ.get("HOST", "0.0.0.0" if lan_flag else "127.0.0.1")
    port = int(os.environ.get("PORT", DEFAULT_LAN_PORT if lan_flag else 5000))
    app.run(host=host, port=port, threaded=True)
