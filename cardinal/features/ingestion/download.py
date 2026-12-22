import os
import re
import subprocess
from pathlib import Path
from threading import Thread

import psycopg

from ...jobs import enqueue, update_progress
from ..catalog.availability import active_episode
from .paths import episode_download_dir


VIDEO_SUFFIXES = {".mkv", ".mp4", ".mov", ".webm", ".m4v"}


class DownloadError(ValueError):
    pass


def upload_limit():
    return os.environ.get("CARDINAL_DOWNLOAD_UPLOAD_LIMIT", "1K")


def stall_seconds():
    return int(os.environ.get("CARDINAL_DOWNLOAD_STALL_SECONDS", "120"))


def timeout_seconds():
    return int(os.environ.get("CARDINAL_DOWNLOAD_TIMEOUT_SECONDS", "3600"))


def aria2_args(source, directory):
    return [
        "aria2c",
        "--dir", str(directory),
        "--seed-time=0",
        f"--max-overall-upload-limit={upload_limit()}",
        f"--bt-stop-timeout={stall_seconds()}",
        "--console-log-level=error",
        "--summary-interval=5",
        "--enable-color=false",
        source,
    ]


def find_video(directory):
    candidates = [path for path in Path(directory).rglob("*")
                  if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_size)


def incomplete(directory):
    return any(Path(directory).rglob("*.aria2"))


def run_aria2(source, directory, callback=None):
    callback = callback or (lambda percent: None)
    try:
        process = subprocess.Popen(aria2_args(source, directory), stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        raise DownloadError("aria2c در دسترس نیست.") from None

    def read_progress():
        last = None
        for line in process.stdout:
            match = re.search(r"\((\d{1,3})%\)", line)
            if match and (percent := min(100, int(match.group(1)))) != last:
                callback(percent)
                last = percent

    reader = Thread(target=read_progress, daemon=True)
    reader.start()
    try:
        code = process.wait(timeout=timeout_seconds())
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        reader.join()
        raise DownloadError("دانلود در زمان مجاز کامل نشد.") from None
    reader.join()
    if code != 0 or incomplete(directory):
        raise DownloadError("دانلود تورنت کامل نشد.")
    video = find_video(directory)
    if video is None:
        raise DownloadError("فایل ویدیویی در خروجی دانلود پیدا نشد.")
    return video


def process(settings, payload):
    episode_id = payload["episode_id"]
    source = payload["source"]
    directory = episode_download_dir(episode_id)
    with psycopg.connect(settings.database_url) as db:
        if not active_episode(db, episode_id):
            return
        db.execute("""
            UPDATE episodes SET download_state='running', download_dir=%s WHERE id=%s
        """, (str(directory), episode_id))
    directory.mkdir(parents=True, exist_ok=True)
    try:
        video = run_aria2(source, directory,
                          lambda percent: update_progress(settings, episode_id, "download", percent))
    except DownloadError as error:
        with psycopg.connect(settings.database_url) as db:
            db.execute("""
                UPDATE episodes SET download_state='failed', download_error=%s WHERE id=%s
            """, (str(error), episode_id))
        raise
    with psycopg.connect(settings.database_url) as db:
        db.execute("""
            UPDATE episodes SET download_state='ready', download_error=NULL, source_path=%s
            WHERE id=%s
        """, (str(video), episode_id))
        enqueue(db, f"intake:{episode_id}", "media", "intake", {"episode_id": episode_id})
