import asyncio
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from aiohttp import web
import yt_dlp

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR", tempfile.gettempdir())) / "tom-txp-downloader"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_ACTIVE = int(os.getenv("MAX_ACTIVE_DOWNLOADS", "2"))
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "500"))
ACTIVE = 0
LOCK = asyncio.Lock()
JOBS = {}
JOB_TTL = 60 * 60

ALLOWED_HOSTS = (
    "youtube.com", "youtu.be", "youtube-nocookie.com",
    "tiktok.com", "instagram.com", "facebook.com", "fb.watch",
    "twitter.com", "x.com", "reddit.com", "pinterest.com",
    "soundcloud.com", "vimeo.com", "dailymotion.com",
)

def valid_url(value):
    try:
        parsed = urlparse(value.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        return parsed.scheme in ("http", "https") and any(
            host == domain or host.endswith("." + domain) for domain in ALLOWED_HOSTS
        )
    except Exception:
        return False

def clean_name(value):
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", value or "download")
    return value.strip(" ._")[:100] or "download"

def download_sync(url, mode, quality, job_id, job_dir):
    template = str(job_dir / "%(title).100B-%(id)s.%(ext)s")
    def hook(data):
        job = JOBS.get(job_id)
        if not job:
            return
        if data.get("status") == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            downloaded = data.get("downloaded_bytes", 0)
            if total and total > 0:
                # Reserve the final 1% for completed processing and file readiness.
                pct = min(98, max(1, int(downloaded * 98 / total)))
            else:
                pct = max(1, min(90, int(job.get("progress", 1)) + 1))
            job["progress"] = max(job.get("progress", 1), pct)
            job["message"] = "Downloading media from the source…"
        elif data.get("status") == "finished":
            job["progress"] = max(job.get("progress", 1), 96)
            job["message"] = "Processing and preparing your file…"

    opts = {
        "outtmpl": template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
        "max_filesize": MAX_FILE_MB * 1024 * 1024,
        "socket_timeout": 35,
        "retries": 5,
        "fragment_retries": 5,
        "file_access_retries": 3,
        "extractor_retries": 3,
        "concurrent_fragment_downloads": 4,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
        "progress_hooks": [hook],
    }
    # Optional cookies file for platforms that require an authenticated session.
    cookies_file = os.getenv("YTDLP_COOKIES", "").strip()
    if cookies_file and Path(cookies_file).is_file():
        opts["cookiefile"] = cookies_file

    if mode == "audio":
        opts.update({
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        })
    else:
        height = int(quality)
        # Prefer a video+audio merge when available; fall back to a combined stream.
        opts["format"] = (
            f"bestvideo[height<={height}]+bestaudio/"
            f"best[height<={height}]/best"
        )
        opts["merge_output_format"] = "mp4"

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = Path(ydl.prepare_filename(info))
        if mode == "audio":
            filename = filename.with_suffix(".mp3")
        if not filename.exists():
            candidates = sorted(job_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not candidates:
                raise RuntimeError("The downloader did not produce a file.")
            filename = candidates[0]
        if filename.stat().st_size > MAX_FILE_MB * 1024 * 1024:
            raise RuntimeError(f"File is larger than the {MAX_FILE_MB} MB limit.")
        return filename, clean_name(info.get("title") or filename.stem)

async def run_job(job_id, url, mode, quality, job_dir):
    global ACTIVE
    try:
        filename, title = await asyncio.to_thread(download_sync, url, mode, quality, job_id, job_dir)
        JOBS[job_id].update({
            "state": "ready", "progress": 100,
            "message": "Your file is ready. Starting download…",
            "filename": str(filename), "title": title,
            "download_name": filename.name,
        })
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        message = str(exc)
        if len(message) > 350:
            message = message[:350]
        JOBS[job_id].update({"state": "error", "error": message or "Download failed.",
                             "message": "The download could not be completed."})
    finally:
        async with LOCK:
            ACTIVE = max(0, ACTIVE - 1)

async def index(_):
    return web.FileResponse(STATIC / "index.html")

async def start_download(request):
    global ACTIVE
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Please send valid JSON."}, status=400)
    url = str(body.get("url", "")).strip()
    mode = body.get("mode", "video")
    quality = str(body.get("quality", "720"))
    if not valid_url(url):
        return web.json_response({
            "ok": False,
            "error": "Enter a supported public video URL (YouTube, TikTok, Instagram, Facebook, X, Reddit, Vimeo, etc.)."
        }, status=400)
    if mode not in ("video", "audio") or quality not in ("360", "480", "720", "1080"):
        return web.json_response({"ok": False, "error": "Invalid download options."}, status=400)
    async with LOCK:
        if ACTIVE >= MAX_ACTIVE:
            return web.json_response({"ok": False, "error": "Server is busy. Please try again shortly."}, status=429)
        ACTIVE += 1
    job_id = uuid.uuid4().hex
    job_dir = DOWNLOAD_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    JOBS[job_id] = {"state": "working", "progress": 1,
                    "message": "Starting your download…", "created": time.time()}
    asyncio.create_task(run_job(job_id, url, mode, quality, job_dir))
    return web.json_response({"ok": True, "job_id": job_id})

async def job_status(request):
    job_id = request.match_info["job_id"]
    job = JOBS.get(job_id)
    if not job:
        return web.json_response({"ok": False, "error": "This download session expired. Please try again."}, status=404)
    return web.json_response({"ok": True, "state": job["state"],
                              "progress": job.get("progress", 1),
                              "message": job.get("message", "") ,
                              "error": job.get("error")})

async def get_file(request):
    job_id = request.match_info["job_id"]
    job = JOBS.get(job_id)
    if not job or job.get("state") != "ready":
        return web.json_response({"ok": False, "error": "The file is not ready yet."}, status=404)
    filename = Path(job["filename"])
    if not filename.is_file():
        return web.json_response({"ok": False, "error": "The temporary file is no longer available."}, status=404)
    response = web.FileResponse(filename, headers={
        "Content-Disposition": f'attachment; filename="{job["download_name"]}"'
    })
    return response

async def health(_):
    return web.json_response({"ok": True, "service": "TOM TxP website downloader",
                              "platforms": ["YouTube", "TikTok", "Instagram", "Facebook"]})

async def cleanup_old_files(_app):
    cutoff = time.time() - JOB_TTL
    for job_id, job in list(JOBS.items()):
        if job.get("created", time.time()) < cutoff:
            JOBS.pop(job_id, None)
            shutil.rmtree(DOWNLOAD_DIR / job_id, ignore_errors=True)
    for item in DOWNLOAD_DIR.iterdir():
        try:
            if item.is_dir() and item.stat().st_mtime < cutoff:
                shutil.rmtree(item, ignore_errors=True)
        except OSError:
            pass

def create_app():
    app = web.Application(client_max_size=1024 * 1024)
    app.on_startup.append(cleanup_old_files)
    app.router.add_get("/", index)
    app.router.add_static("/static/", STATIC, show_index=False)
    app.router.add_get("/health", health)
    app.router.add_post("/api/download", start_download)
    app.router.add_get("/api/status/{job_id}", job_status)
    app.router.add_get("/api/file/{job_id}", get_file)
    return app

if __name__ == "__main__":
    web.run_app(create_app(), host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8080")))
