import json
import subprocess
from pathlib import Path

import psycopg

from ...jobs import enqueue
from ..catalog.availability import active_anime


class IntakeError(ValueError):
    pass


def register(connection, anime_id, episode_num, source=None, subtitle=None, subtitle_index=None,
             *, magnet=None):
    if episode_num < 1 or (subtitle and subtitle_index is not None):
        raise IntakeError("Use a positive episode number and choose one subtitle source.")
    if subtitle_index is not None and subtitle_index < 0:
        raise IntakeError("Subtitle stream index must be nonnegative.")
    if not active_anime(connection, anime_id):
        raise IntakeError("Anime is not registered.")
    if magnet is not None:
        if source is not None:
            raise IntakeError("Choose either a video file or a magnet link.")
        return _register_magnet(connection, anime_id, episode_num, magnet)
    if source is None:
        raise IntakeError("Video file not found.")
    source = Path(source).resolve()
    if not source.is_file():
        raise IntakeError("Video file not found.")
    subtitle = Path(subtitle).resolve() if subtitle else None
    if subtitle and subtitle.suffix.lower() not in {".ass", ".srt"}:
        raise IntakeError("Subtitle file must use ASS or SRT.")
    connection.execute("""
        INSERT INTO episodes (anime_id, episode_num, source_path, subtitle_path, subtitle_index)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (anime_id, episode_num) DO NOTHING
    """, (anime_id, episode_num, str(source), str(subtitle) if subtitle else None, subtitle_index))
    episode_id = connection.execute("""
        SELECT id FROM episodes WHERE anime_id = %s AND episode_num = %s
    """, (anime_id, episode_num)).fetchone()[0]
    enqueue(connection, f"intake:{episode_id}", "media", "intake", {"episode_id": episode_id})
    return episode_id


def _register_magnet(connection, anime_id, episode_num, magnet):
    magnet = magnet.strip()
    if not magnet.startswith("magnet:"):
        raise IntakeError("Magnet link must start with magnet:.")
    connection.execute("""
        INSERT INTO episodes (anime_id, episode_num, source_origin, download_state)
        VALUES (%s, %s, 'torrent', 'pending')
        ON CONFLICT (anime_id, episode_num) DO NOTHING
    """, (anime_id, episode_num))
    episode_id, origin, state = connection.execute("""
        SELECT id, source_origin, download_state FROM episodes
        WHERE anime_id = %s AND episode_num = %s
    """, (anime_id, episode_num)).fetchone()
    if origin == "torrent" and state != "ready":
        enqueue(connection, f"download:{episode_id}", "media", "download",
                {"episode_id": episode_id, "source": magnet})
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
