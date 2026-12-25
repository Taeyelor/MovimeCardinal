import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from threading import Thread

import psycopg

from ...jobs import enqueue, update_progress
from ..ingestion.paths import download_root
from . import render_settings


PROFILES = {1080: (1920, 24, "128k"), 720: (1280, 26, "96k")}


class RenderError(ValueError):
    pass


def apply_font(document):
    fields = None
    in_styles = False
    output = []
    for line in document.splitlines():
        if line.strip().startswith("["):
            in_styles = line.strip().casefold() in {"[v4+ styles]", "[v4 styles]"}
        label, delimiter, content = line.partition(":")
        if in_styles and label.casefold() == "format":
            fields = [field.strip().casefold() for field in content.split(",")]
        if in_styles and label.casefold() == "style" and fields and "fontname" in fields:
            values = content.split(",")
            if len(values) == len(fields):
                values[fields.index("fontname")] = "Vazirmatn"
                if "encoding" in fields:
                    values[fields.index("encoding")] = "-1"
                line = label + delimiter + ",".join(values)
        output.append(re.sub(r"\\fn[^\\}]*", lambda _: r"\fnVazirmatn", line)
                      if label.casefold() == "dialogue" else line)
    return "\n".join(output) + "\n"


def run(args, *, cwd=None, timeout=30):
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as error:
        raise RenderError(f"Media tool is unavailable: {args[0]}") from error
    except subprocess.TimeoutExpired as error:
        raise RenderError(f"Media command timed out after {timeout} seconds.") from error
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise RenderError(lines[-1] if lines else "Media command failed.")
    return result.stdout


def probe(path):
    return json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                           "-of", "json", str(path)]))


def validate(path, height):
    width, _, _ = PROFILES[height]
    info = probe(path)
    video = next((track for track in info["streams"] if track["codec_type"] == "video"), {})
    audio = next((track for track in info["streams"] if track["codec_type"] == "audio"), {})
    if (video.get("height") != height or video.get("width") != width
            or video.get("codec_name") != "hevc" or video.get("pix_fmt") != "yuv420p"
            or audio.get("codec_name") != "aac"
            or float(info["format"].get("duration", 0)) <= 0):
        raise RenderError(f"Invalid {height}p rendition.")


def run_render(args, cwd, timeout, callback, duration, index, height):
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as errors:
        process = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=errors,
                                   text=True, bufsize=1)

        def read_progress():
            last = None
            for line in process.stdout:
                key, separator, value = line.strip().partition("=")
                if separator and key == "out_time_us" and duration > 0:
                    try:
                        fraction = max(0, min(1, int(value) / 1000000 / duration))
                        percent = int((index + fraction) * 50)
                        if percent != last:
                            callback(percent, f"{height}p")
                            last = percent
                    except ValueError:
                        continue

        reader = Thread(target=read_progress, daemon=True)
        reader.start()
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            reader.join()
            raise
        reader.join()
        if code:
            errors.seek(0)
            lines = errors.read().strip().splitlines()
            raise RenderError(lines[-1] if lines else "Media command failed.")


def render_video(source, subtitles, destination, font, options=None, callback=None):
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    font = Path(font).resolve()
    if not font.is_file():
        raise RenderError("Set CARDINAL_FONT_PATH to a Vazirmatn font file.")
    filters = run(["ffmpeg", "-hide_banner", "-filters"])
    if not re.search(r"^\s*\S+\s+ass\s+V->V", filters, re.MULTILINE):
        raise RenderError("FFmpeg must provide the libass ass filter.")
    source_info = probe(source)
    if not any(track["codec_type"] == "audio" for track in source_info["streams"]):
        raise RenderError("The source has no audio stream.")
    try:
        duration = float(source_info["format"].get("duration", 0))
    except (ValueError, TypeError):
        duration = 0
    options = render_settings.validate(options or {"preset": "fast", "crf_720": 26, "crf_1080": 24, "threads": 2})
    callback = callback or (lambda percent, detail: None)
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="render-", dir=destination) as directory:
        work = Path(directory)
        (work / "subtitle.ass").write_text(apply_font(subtitles), encoding="utf-8")
        (work / "fonts").mkdir()
        shutil.copyfile(font, work / "fonts" / "Vazirmatn.ttf")
        for index, (height, (width, _, audio_rate)) in enumerate(PROFILES.items()):
            output = work / f"{height}.mp4"
            hardsub = height == 1080
            origin = source if hardsub else work / "1080.mp4"
            video_filter = (
                f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2"
                f"{'' if hardsub else ':flags=lanczos'},"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
            )
            if hardsub:
                video_filter += ",ass=subtitle.ass:fontsdir=fonts"
            audio = ["-c:a", "aac", "-b:a", audio_rate] if hardsub else ["-c:a", "copy"]
            run_render(["ffmpeg", "-nostdin", "-v", "error", "-progress", "pipe:1", "-nostats", "-i", str(origin),
                 "-map", "0:v:0", "-map", "0:a:0", "-vf", video_filter,
                 "-c:v", "libx265", "-preset", options["preset"], "-crf", str(options[f"crf_{height}"]),
                 "-x265-params", f"aq-mode=3:pools={options['threads']}:frame-threads=1", "-pix_fmt", "yuv420p", "-tag:v", "hvc1",
                 *audio, "-movflags", "+faststart", str(output)],
                cwd=work, timeout=21600, callback=callback, duration=duration, index=index, height=height)
            validate(output, height)
        for height in PROFILES:
            (work / f"{height}.mp4").replace(destination / f"{height}.mp4")
    return {height: str(destination / f"{height}.mp4") for height in PROFILES}


def process(settings, episode_id, attempt=1):
    with psycopg.connect(settings.database_url) as connection:
        row = connection.execute("""
            SELECT source_path, proofread_ass, render_status FROM episodes WHERE id = %s
        """, (episode_id,)).fetchone()
        options = render_settings.current(connection)
    if row is None or row[2] != "pending":
        return
    if row[1] is None:
        raise RenderError("Proofreading must finish before rendering.")
    directory = Path(os.environ.get("CARDINAL_MEDIA_DIR", "var/media")) / str(episode_id) / str(attempt)
    outputs = render_video(row[0], row[1], directory, os.environ.get("CARDINAL_FONT_PATH", ""), options,
                           lambda percent, detail: update_progress(settings, episode_id, "render", percent, detail))
    with psycopg.connect(settings.database_url) as connection:
        status = connection.execute("SELECT render_status FROM episodes WHERE id = %s FOR UPDATE",
                                    (episode_id,)).fetchone()[0]
        if status != "pending":
            return
        for height, path in outputs.items():
            connection.execute("""
                INSERT INTO renditions (episode_id, height, local_path) VALUES (%s, %s, %s)
                ON CONFLICT (episode_id, height) DO UPDATE SET local_path = EXCLUDED.local_path
            """, (episode_id, height, path))
        connection.execute("UPDATE episodes SET render_status = 'review' WHERE id = %s",
                           (episode_id,))
        cleanup_source(connection, episode_id)


def review(connection, episode_id, action):
    from ..catalog.availability import active_episode

    if not active_episode(connection, episode_id):
        raise RenderError("Episode is unavailable.")
    if action == "redo":
        row = connection.execute("""
            UPDATE episodes SET render_status = 'pending'
            WHERE id = %s AND render_status = 'rejected' RETURNING id
        """, (episode_id,)).fetchone()
        if not row:
            raise RenderError("Only a rejected render can be queued for review again.")
        attempt = connection.execute("""
            SELECT 1 + count(*) FROM jobs WHERE kind = 'render' AND payload ->> 'episode_id' = %s
        """, (str(episode_id),)).fetchone()[0]
        enqueue(connection, f"render:{episode_id}:{attempt}", "media", "render",
                {"episode_id": episode_id, "attempt": attempt})
        return
    row = connection.execute("""
        SELECT render_status FROM episodes WHERE id = %s FOR UPDATE
    """, (episode_id,)).fetchone()
    if not row or row[0] != "review":
        raise RenderError("Only an episode waiting for review can be approved or rejected.")
    if action == "approve":
        renditions = dict(connection.execute("""
            SELECT height, local_path FROM renditions WHERE episode_id = %s
        """, (episode_id,)))
        if set(renditions) != set(PROFILES):
            raise RenderError("Both renditions are required.")
        for height, path in renditions.items():
            validate(path, height)
    connection.execute("UPDATE episodes SET render_status = %s WHERE id = %s",
                       ("ready" if action == "approve" else "rejected", episode_id))
    if action == "approve":
        cleanup_source(connection, episode_id)


def cleanup_source(connection, episode_id):
    row = connection.execute("""
        SELECT source_origin, download_dir FROM episodes WHERE id = %s
    """, (episode_id,)).fetchone()
    if not row or row[0] not in {"torrent", "direct"} or not row[1]:
        return
    directory = Path(row[1]).resolve()
    root = download_root()
    if directory == root or not directory.is_relative_to(root):
        return
    shutil.rmtree(directory, ignore_errors=True)
    if directory.exists():
        print(f"cleanup_source: could not remove {directory}", flush=True)
