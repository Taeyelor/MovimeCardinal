import json
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

from ...jobs import enqueue
from ..catalog.availability import active_anime


class IntakeError(ValueError):
    pass


def direct_link(url):
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise IntakeError("لینک مستقیم باید نشانی HTTP یا HTTPS معتبر باشد.")
    return url


def register(connection, anime_id, episode_num, source=None, subtitle=None, subtitle_index=None,
             *, magnet=None, direct_url=None):
    if episode_num < 1 or (subtitle and subtitle_index is not None):
        raise IntakeError("شمارهٔ قسمت باید مثبت باشد و فقط یک منبع زیرنویس انتخاب شود.")
    if subtitle_index is not None and subtitle_index < 0:
        raise IntakeError("شمارهٔ مسیر زیرنویس نمی‌تواند منفی باشد.")
    if not active_anime(connection, anime_id):
        raise IntakeError("انیمه ثبت نشده است.")
    downloads = [(origin, value) for origin, value in
                 (("torrent", magnet), ("direct", direct_url)) if value is not None]
    if len(downloads) > 1 or (downloads and source is not None):
        raise IntakeError("فقط یکی از فایل ویدیو، لینک magnet یا لینک مستقیم را وارد کنید.")
    subtitle_path = str(Path(subtitle).resolve()) if subtitle else None
    if subtitle_path and Path(subtitle_path).suffix.lower() not in {".ass", ".srt"}:
        raise IntakeError("فایل زیرنویس باید ASS یا SRT باشد.")
    if downloads:
        origin, value = downloads[0]
        if origin == "torrent":
            value = value.strip()
            if not value.startswith("magnet:"):
                raise IntakeError("لینک magnet باید با magnet: شروع شود.")
        else:
            value = direct_link(value)
        return _register_download(connection, anime_id, episode_num, origin, value, subtitle_path)
    if source is None:
        raise IntakeError("فایل ویدیو پیدا نشد.")
    source = Path(source).resolve()
    if not source.is_file():
        raise IntakeError("فایل ویدیو پیدا نشد.")
    connection.execute("""
        INSERT INTO episodes (anime_id, episode_num, source_path, subtitle_path, subtitle_index)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (anime_id, episode_num) DO NOTHING
    """, (anime_id, episode_num, str(source), subtitle_path, subtitle_index))
    episode_id, existing_subtitle = connection.execute("""
        SELECT id, subtitle_path FROM episodes WHERE anime_id = %s AND episode_num = %s
    """, (anime_id, episode_num)).fetchone()
    _attach_subtitle(connection, episode_id, subtitle_path, existing_subtitle)
    enqueue(connection, f"intake:{episode_id}", "media", "intake", {"episode_id": episode_id})
    return episode_id


def _attach_subtitle(connection, episode_id, subtitle_path, existing_subtitle):
    if subtitle_path and existing_subtitle is None:
        connection.execute("UPDATE episodes SET subtitle_path = %s WHERE id = %s",
                           (subtitle_path, episode_id))


def _register_download(connection, anime_id, episode_num, origin, source, subtitle_path):
    connection.execute("""
        INSERT INTO episodes (anime_id, episode_num, source_origin, download_state, subtitle_path)
        VALUES (%s, %s, %s, 'pending', %s)
        ON CONFLICT (anime_id, episode_num) DO NOTHING
    """, (anime_id, episode_num, origin, subtitle_path))
    episode_id, existing_origin, state, existing_subtitle = connection.execute("""
        SELECT id, source_origin, download_state, subtitle_path FROM episodes
        WHERE anime_id = %s AND episode_num = %s
    """, (anime_id, episode_num)).fetchone()
    _attach_subtitle(connection, episode_id, subtitle_path, existing_subtitle)
    if existing_origin == origin and state != "ready":
        enqueue(connection, f"download:{episode_id}", "media", "download",
                {"episode_id": episode_id, "source": source})
    return episode_id


def command_output(args):
    try:
        result = subprocess.run(args, capture_output=True, check=True, timeout=180)
    except subprocess.CalledProcessError as exc:
        raise IntakeError("FFmpeg could not read the selected media or subtitle.") from exc
    return result.stdout


def extract(source, subtitle=None, subtitle_index=None):
    tracks = json.loads(command_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=index,codec_type,codec_name",
        "-of", "json", source,
    ]))["streams"]
    if not any(track["codec_type"] == "video" for track in tracks):
        raise IntakeError("The media contains no video stream.")
    if subtitle and Path(subtitle).suffix.lower() == ".ass":
        try:
            output = Path(subtitle).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise IntakeError("ASS subtitle could not be read.") from exc
    else:
        mapping = "0:s:0"
        if not subtitle:
            supported = {"ass", "ssa", "subrip", "srt"}
            selected = next((track for track in tracks
                             if track["codec_type"] == "subtitle" and
                             track.get("codec_name") in supported and
                             (subtitle_index is None or track["index"] == subtitle_index)), None)
            if selected is None:
                raise IntakeError("No supported ASS/SRT subtitle stream found.")
            mapping = f"0:{selected['index']}"
        output = command_output([
            "ffmpeg", "-nostdin", "-v", "error", "-i", subtitle or source,
            "-map", mapping, "-c:s", "ass", "-f", "ass", "pipe:1",
        ]).decode("utf-8-sig")
    if not any(line.startswith("Dialogue:") for line in output.splitlines()):
        raise IntakeError("Subtitle contains no dialogue.")
    return output


def process(settings, episode_id):
    with psycopg.connect(settings.database_url) as connection:
        row = connection.execute("""
            SELECT source_path, subtitle_path, subtitle_index, extracted_ass
            FROM episodes WHERE id = %s
        """, (episode_id,)).fetchone()
    if row is None or row[3] is not None:
        return
    try:
        output = extract(*row[:3])
    except IntakeError as exc:
        with psycopg.connect(settings.database_url) as connection:
            connection.execute("UPDATE episodes SET intake_error = %s WHERE id = %s",
                               (str(exc), episode_id))
        raise
    with psycopg.connect(settings.database_url) as connection:
        connection.execute("UPDATE episodes SET extracted_ass = %s, intake_error = NULL WHERE id = %s",
                           (output, episode_id))
        enqueue(connection, f"translate:{episode_id}", "media", "translate", {"episode_id": episode_id})
