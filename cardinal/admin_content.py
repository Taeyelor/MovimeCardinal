import json
from os import environ
from pathlib import Path

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for
from psycopg.rows import dict_row

from .admin import change, connect, permitted
from .anime_deletion import deletion_preview, request_deletion, retry_deletion
from .catalog import MAX_LINKS, save_links
from .covers import cover_path, store_cover
from .intake import CATALOG_FIELDS, SEASONS, STATUSES, register, save_anime
from .render import review

content = Blueprint("content", __name__, url_prefix="/content")
VIDEO_SUFFIXES = {".mkv", ".mp4", ".mov", ".webm", ".m4v"}
SUBTITLE_SUFFIXES = {".ass", ".srt"}


def input_root():
    return Path(environ.get("CARDINAL_ADMIN_INBOX", "var/inbox")).resolve()


def contained_file(root, name, suffixes):
    candidate = root / name
    path = candidate.resolve()
    if (not path.is_relative_to(root) or not path.is_file()
            or path.suffix.lower() not in suffixes):
        raise ValueError("File not available.")
    return path


def inbox_files():
    root = input_root()
    files = []
    for entry in root.iterdir() if root.is_dir() else ():
        try:
            path = contained_file(root, entry.name, VIDEO_SUFFIXES | SUBTITLE_SUFFIXES)
        except (ValueError, RuntimeError, OSError):
            continue
        files.append((entry.name, path.suffix.lower() in VIDEO_SUFFIXES))
    return sorted(files)


def selected_file(name, suffixes):
    if not name or Path(name).name != name:
        raise ValueError("Select a file from the inbox.")
    try:
        return contained_file(input_root(), name, suffixes)
    except (RuntimeError, OSError) as error:
        raise ValueError("File not available.") from error


@content.get("/")
@permitted("content")
def listing():
    state = request.args.get("state")
    state = state if state in {"review", "pending", "ready", "rejected"} else None
    with connect() as db:
        animes = db.execute("""
            SELECT id,title_en FROM animes
            WHERE NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id) ORDER BY id DESC
        """).fetchall()
        episodes = db.execute("""
            SELECT e.id,a.title_en,e.episode_num,e.render_status,e.published_at,e.intake_error IS NOT NULL
            FROM episodes e JOIN animes a ON a.id=e.anime_id
            WHERE (%s::text IS NULL OR e.render_status=%s)
              AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=a.id) ORDER BY e.id DESC
        """, (state, state)).fetchall()
        deletions = db.execute("""
            SELECT anime_id,title FROM anime_deletions WHERE completed_at IS NULL ORDER BY requested_at DESC
        """).fetchall()
    return render_template("content.html", animes=animes, episodes=episodes, state=state, deletions=deletions)


@content.route("/anime/<int:anime_id>/delete", methods=("GET", "POST"))
@permitted("content")
def delete_anime(anime_id):
    if request.method == "POST":
        def submit(db):
            if request.form.get("confirm") != "yes":
                raise ValueError("برای حذف دائمی باید درخواست را تأیید کنید.")
            return request_deletion(db, anime_id)

        change("anime_delete_request", anime_id, submit, lambda error: str(error)
               if isinstance(error, ValueError) else "درخواست حذف ثبت نشد.")
        return redirect(url_for("content.delete_anime", anime_id=anime_id), code=303)
    with connect() as db:
        deletion = db.execute("""
            SELECT d.title,d.completed_at,d.remaining,j.status,d.manual_step
            FROM anime_deletions d LEFT JOIN jobs j ON j.job_key='anime-delete:' || d.anime_id
            WHERE d.anime_id=%s
        """, (anime_id,)).fetchone()
        preview = None if deletion else deletion_preview(db, anime_id)
    if deletion is None and preview is None:
        abort(404)
    return render_template("anime_delete.html", anime_id=anime_id, deletion=deletion, preview=preview)


@content.post("/anime/<int:anime_id>/delete/retry")
@permitted("content")
def retry_anime_deletion(anime_id):
    manual = request.form.get("manual_step")

    def submit(db):
        if manual is not None and request.form.get("verified") != "yes":
            raise ValueError("ابتدا نتیجهٔ اقدام دستی را تأیید کنید.")
        return retry_deletion(db, anime_id, manual)

    change("anime_delete_manual" if manual is not None else "anime_delete_retry", anime_id, submit,
           lambda error: str(error) if isinstance(error, ValueError) else "ادامهٔ پاک‌سازی ثبت نشد.",
           use_result_subject=True)
    return redirect(url_for("content.delete_anime", anime_id=anime_id), code=303)


@content.route("/anime", defaults={"anime_id": None}, methods=("GET", "POST"))
@content.route("/anime/<int:anime_id>", methods=("GET", "POST"))
@permitted("content")
def anime(anime_id):
    if request.method == "POST":
        uploaded = None

        def save(db):
            nonlocal uploaded
            metadata = {field: request.form.get(field, "") for field in CATALOG_FIELDS
                        if field != "cover_path"}
            for field in ("genres", "themes", "studios"):
                metadata[field] = metadata[field].splitlines()
            metadata["creators"] = [
                dict(zip(("name", "role"), (line.split("|", 1) + [""])[:2]))
                for line in metadata["creators"].splitlines() if line.strip()
            ]
            image = request.files.get("cover")
            if image and image.filename:
                uploaded = store_cover(image.stream)
                metadata["cover_path"] = uploaded
            elif request.form.get("remove_cover"):
                metadata["cover_path"] = None
            try:
                glossary = json.loads(request.form.get("glossary", "{}"))
            except ValueError:
                raise ValueError("واژه‌نامه باید JSON معتبر باشد.") from None
            saved_id = save_anime(db, request.form.get("title", ""), request.form.get("synopsis", ""),
                                  glossary, anime_id, metadata=metadata)
            save_links(db, saved_id, request.form.getlist("link_target"),
                       request.form.getlist("link_label"), set(request.form.getlist("remove_link")))
            return saved_id

        result = change("anime_save", anime_id, save, lambda error: str(error)
                        if isinstance(error, ValueError) else "اطلاعات انیمه ذخیره نشد.")
        if result is None and uploaded:
            cover_path(uploaded).unlink(missing_ok=True)
        if result is not None:
            flash("اطلاعات انیمه ذخیره شد.", "success")
        return redirect(url_for("content.anime", anime_id=anime_id) if result is None else
                        url_for("content.anime", anime_id=result), code=303)
    values = {"glossary": {}}
    with connect() as db:
        if anime_id is not None:
            if db.execute("SELECT 1 FROM anime_deletions WHERE anime_id=%s", (anime_id,)).fetchone():
                return redirect(url_for("content.delete_anime", anime_id=anime_id))
            values = db.cursor(row_factory=dict_row).execute("""
                SELECT *,coalesce(synopsis_en,synopsis) AS model_synopsis FROM animes WHERE id=%s
            """, (anime_id,)).fetchone()
            if values is None:
                abort(404)
        links = db.execute("""
            SELECT target_anime_id,label FROM anime_links WHERE anime_id=%s
            AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=target_anime_id) ORDER BY position
        """, (anime_id,)).fetchall()
        targets = db.execute("""
            SELECT id,coalesce(title_fa,title_en) FROM animes WHERE id IS DISTINCT FROM %s
            AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id) ORDER BY id DESC
        """, (anime_id,)).fetchall()
    links += [(None, "")] * min(2, MAX_LINKS - len(links))
    return render_template("anime.html", values=values, anime_id=anime_id,
                           seasons=SEASONS, statuses=STATUSES, links=links, targets=targets)


@content.get("/anime/<int:anime_id>/cover")
@permitted("content")
def anime_cover(anime_id):
    with connect() as db:
        row = db.execute("""
            SELECT cover_path FROM animes WHERE id=%s
            AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id)
        """, (anime_id,)).fetchone()
    if not row or not row[0]:
        abort(404)
    try:
        return send_file(cover_path(row[0]), mimetype="image/jpeg", max_age=0)
    except ValueError:
        abort(404)


@content.route("/intake", methods=("GET", "POST"))
@permitted("content")
def intake():
    if request.method == "GET":
        return intake_form()

    def submit(db):
        anime_id = int(request.form.get("anime", ""))
        number = int(request.form.get("number", ""))
        video = selected_file(request.form.get("video", ""), VIDEO_SUFFIXES)
        name = request.form.get("subtitle", "")
        subtitle = selected_file(name, SUBTITLE_SUFFIXES) if name else None
        stream = request.form.get("stream", "")
        return register(db, anime_id, number, video, subtitle, int(stream) if stream else None)

    result = change("episode_intake", None, submit,
                    "قسمت ثبت نشد. انیمه، شماره و فایل‌ها را بررسی کنید و فقط یک منبع زیرنویس انتخاب کنید.")
    if result is None:
        return intake_form(request.form), 422
    flash("قسمت ثبت شده است؛ وضعیت پردازش را در همین صفحه ببینید.", "success")
    return redirect(url_for("content.episode", episode_id=result), code=303)


def intake_form(values=None):
    with connect() as db:
        animes = db.execute("""
            SELECT id,title_en FROM animes
            WHERE NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id) ORDER BY id DESC
        """).fetchall()
    return render_template("intake.html", animes=animes, files=inbox_files(), values=values or {})


@content.get("/episode/<int:episode_id>")
@permitted("content")
def episode(episode_id):
    with connect() as db:
        info = db.execute("""
            SELECT a.title_en,e.episode_num,e.render_status,e.extracted_ass IS NOT NULL,
                   e.translated_ass IS NOT NULL,e.proofread_ass IS NOT NULL,
                   e.intake_error,e.published_at FROM episodes e
            JOIN animes a ON a.id=e.anime_id WHERE e.id=%s
            AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=a.id)
        """, (episode_id,)).fetchone()
        files = dict(db.execute("SELECT height,local_path FROM renditions WHERE episode_id=%s",
                                (episode_id,)))
        state = db.execute("""
            SELECT DISTINCT ON (kind) kind,status,last_error FROM jobs
            WHERE kind IN ('intake','translate','proofread','render') AND payload->>'episode_id'=%s
            ORDER BY kind,id DESC
        """, (str(episode_id),)).fetchall()
    if info is None:
        abort(404)
    available = {height for height, path in files.items() if rendition_file(path)}
    return render_template("episode.html", episode_id=episode_id, info=info, available=available,
                           states={kind: (status, error) for kind, status, error in state})


def rendition_file(name):
    root = Path(environ.get("CARDINAL_MEDIA_DIR", "var/media")).resolve()
    try:
        return contained_file(root, name, {".mp4"})
    except (ValueError, RuntimeError, OSError):
        return None


@content.post("/episode/<int:episode_id>/review")
@permitted("content")
def review_episode(episode_id):
    action = request.form.get("action")
    if action not in {"approve", "reject", "redo"}:
        abort(400)
    def submit(db):
        review(db, episode_id, action)
        return True

    if change(f"render_{action}", episode_id, submit,
              "بازبینی ثبت نشد. وضعیت و اعتبار هر دو خروجی را بررسی کنید."):
        flash({"approve": "هر دو کیفیت تأیید شدند.", "reject": "رد خروجی ثبت شد.",
               "redo": "درخواست رندر دوباره ثبت شد."}[action], "success")
    return redirect(url_for("content.episode", episode_id=episode_id), code=303)


@content.get("/episode/<int:episode_id>/video/<int:height>")
@permitted("content")
def video(episode_id, height):
    with connect() as db:
        row = db.execute("""
            SELECT r.local_path FROM renditions r JOIN episodes e ON e.id=r.episode_id
            WHERE r.episode_id=%s AND r.height=%s
            AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=e.anime_id)
        """, (episode_id, height)).fetchone()
    path = rendition_file(row[0]) if row else None
    if not path:
        abort(404)
    try:
        return send_file(path, mimetype="video/mp4", conditional=True, etag=False,
                         download_name=f"{height}.mp4")
    except FileNotFoundError:
        abort(404)
