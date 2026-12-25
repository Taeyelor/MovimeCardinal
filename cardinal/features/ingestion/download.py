import os
import re
import shutil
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


def aria2_args(source, directory, origin="torrent"):
    args = [
        "aria2c",
        "--dir", str(directory),
        f"--max-overall-upload-limit={upload_limit()}",
        "--console-log-level=error",
        "--summary-interval=5",
        "--enable-color=false",
    ]
    if origin == "direct":
        args.append("--continue=true")
    else:
        args.extend(["--seed-time=0", f"--bt-stop-timeout={stall_seconds()}"])
    return args + [source]


def has_video_stream(path):
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return "video" in result.stdout.split()


def find_video(directory):
    files = [path for path in Path(directory).rglob("*")
             if path.is_file() and path.stat().st_size > 0 and path.suffix != ".aria2"]
    candidates = [path for path in files if path.suffix.lower() in VIDEO_SUFFIXES]
    if candidates:
        return max(candidates, key=lambda path: path.stat().st_size)
    for path in sorted(files, key=lambda path: path.stat().st_size, reverse=True):
        if has_video_stream(path):
            return path
    return None


def incomplete(directory):
    return any(Path(directory).rglob("*.aria2"))


CONTROL_ERRORS = (
    "Failed to read from the segment file",
    "Failed to load control file",
    "Unsupported ctrl file version",
)


def clean_controls(directory, corrupt_only=True):
    """Remove aria2 control files that block every retry.

    A control file left behind by an interrupted write (for example when the
    disk filled up) can be empty or unreadable. aria2 then aborts with
    "Failed to read from the segment file" before touching the network, so the
    download never recovers. Drop the control file together with the partial
    data it belongs to so the next run starts cleanly.
    """
    removed = False
    for control in Path(directory).glob("*.aria2"):
        if corrupt_only and control.stat().st_size > 0:
            continue
        data = control.with_suffix("")
        control.unlink(missing_ok=True)
        if data.is_dir():
            shutil.rmtree(data, ignore_errors=True)
        else:
            data.unlink(missing_ok=True)
        removed = True
    return removed


def run_aria2_once(source, directory, callback, origin="torrent"):
    try:
        process = subprocess.Popen(aria2_args(source, directory, origin), stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        raise DownloadError("aria2c در دسترس نیست.") from None
    output = []

    def read_progress():
        last = None
        for line in process.stdout:
            output.append(line.rstrip())
            del output[:-20]
            match = re.search(r"\((\d{1,3})%\)", line)
            # aria2 reports 100% for the magnet metadata step; keep the bar
            # below 100 until the download itself finishes.
            if match and (percent := min(99, int(match.group(1)))) != last:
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
    return code, "\n".join(output)


def run_aria2(source, directory, callback=None, origin="torrent"):
    callback = callback or (lambda percent: None)
    clean_controls(directory)
    code, output = run_aria2_once(source, directory, callback, origin)
    if (code != 0 or incomplete(directory)) and any(
            marker in output for marker in CONTROL_ERRORS) and clean_controls(directory, corrupt_only=False):
        code, output = run_aria2_once(source, directory, callback, origin)
    if code != 0 or incomplete(directory):
        detail = " | ".join(line.strip() for line in output.splitlines()[-4:] if line.strip())
        raise DownloadError("دانلود کامل نشد." + (f" ({detail[:300]})" if detail else ""))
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
        row = db.execute("SELECT source_origin FROM episodes WHERE id=%s", (episode_id,)).fetchone()
        origin = row[0] if row else "torrent"
        db.execute("""
            UPDATE episodes SET download_state='running', download_dir=%s WHERE id=%s
        """, (str(directory), episode_id))
    directory.mkdir(parents=True, exist_ok=True)
    try:
        video = run_aria2(source, directory,
                          lambda percent: update_progress(settings, episode_id, "download", percent),
                          origin)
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
