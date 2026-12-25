import json
from os import environ
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for
from psycopg.rows import dict_row

from .features.catalog.availability import active_title_sql, deletion_requested
from .admin import change, connect, permitted
from .features.catalog.deletion import deletion_preview, request_deletion, retry_deletion
from .features.catalog.entries import MAX_LINKS, save_links
from .features.catalog.covers import cover_path, store_cover
from .features.catalog.metadata import ANIME_FIELDS, WEEKDAYS, save_anime
from .features.catalog.taxonomy import (
    KIND_LABELS, KINDS, add_code, code_options, delete_code, list_codes, load_anime_codes,
    move_code, rename_code,
)
from .features.catalog.translation import translate_text
from .features.ingestion.paths import media_root
from .features.localization.intake import IntakeError, register
from .features.localization.render import review
from .features.localization.retry import retry_episode
from .features.localization import render_settings
from .features.ingestion import onboarding
from .pagination import page_url, paginate, parse_page

content = Blueprint("content", __name__, url_prefix="/content")
VIDEO_SUFFIXES = {".mkv", ".mp4", ".mov", ".webm", ".m4v"}
SUBTITLE_SUFFIXES = {".ass", ".srt"}
SUBTITLE_UPLOAD_OVERHEAD = 256 * 1024


def subtitle_upload_limit():
    return int(environ.get("CARDINAL_SUBTITLE_UPLOAD_LIMIT", 5 * 1024 * 1024))


def subtitle_upload_root():
    return media_root() / "uploads" / "subtitles"


def store_subtitle(upload):
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in SUBTITLE_SUFFIXES:
        raise IntakeError("فایل زیرنویس باید ASS یا SRT باشد.")
    limit = subtitle_upload_limit()
    data = upload.stream.read(limit + 1)
    if not data:
        raise IntakeError("فایل زیرنویس خالی است.")
    if len(data) > limit:
        raise IntakeError("حجم فایل زیرنویس بیش از حد مجاز است.")
    try:
        root = subtitle_upload_root()
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{uuid4().hex}{suffix}"
        path.write_bytes(data)
    except OSError:
        raise IntakeError("ذخیرهٔ زیرنویس انجام نشد؛ دسترسی پوشهٔ رسانه را بررسی کنید.") from None
    return path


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
    page = parse_page(request.args.get("page"))
    query = request.args.get("q", "").strip()
    status_raw = request.args.get("status", "").strip()
    status = int(status_raw) if status_raw.isdigit() else None
    with connect() as db:
        total = db.execute(f"""
            SELECT count(*) FROM animes a
            WHERE {active_title_sql("a.id")}
              AND (%s='' OR a.title_fa ILIKE %s OR a.title_en ILIKE %s OR a.title_original ILIKE %s)
              AND (%s::bigint IS NULL OR EXISTS (
                    SELECT 1 FROM anime_codes ac
                    WHERE ac.anime_id=a.id AND ac.kind='status' AND ac.code_id=%s))
        """, (query, f"%{query}%", f"%{query}%", f"%{query}%", status, status)).fetchone()[0]
        pagination = paginate(total, page)
        animes = db.cursor(row_factory=dict_row).execute(f"""
            SELECT a.id, a.title_en, a.title_fa, a.title_original, a.cover_path, a.release_year,
                   (SELECT c.value FROM anime_codes ac JOIN catalog_codes c ON c.id=ac.code_id
                    WHERE ac.anime_id=a.id AND ac.kind='status' ORDER BY ac.position LIMIT 1) AS status,
                   (SELECT c.value FROM anime_codes ac JOIN catalog_codes c ON c.id=ac.code_id
                    WHERE ac.anime_id=a.id AND ac.kind='season' ORDER BY ac.position LIMIT 1) AS release_season,
                   (SELECT count(*) FROM episodes e WHERE e.anime_id=a.id) AS episode_count,
                   (SELECT count(*) FROM episodes e WHERE e.anime_id=a.id
                    AND e.published_at IS NOT NULL) AS published_count,
                   (SELECT max(e.created_at) FROM episodes e WHERE e.anime_id=a.id) AS last_episode_at
            FROM animes a
            WHERE {active_title_sql("a.id")}
              AND (%s='' OR a.title_fa ILIKE %s OR a.title_en ILIKE %s OR a.title_original ILIKE %s)
              AND (%s::bigint IS NULL OR EXISTS (
                    SELECT 1 FROM anime_codes ac
                    WHERE ac.anime_id=a.id AND ac.kind='status' AND ac.code_id=%s))
            ORDER BY a.id DESC
            LIMIT %s OFFSET %s
        """, (query, f"%{query}%", f"%{query}%", f"%{query}%", status, status,
              pagination["page_size"], pagination["offset"])).fetchall()
        deletions = db.execute("""
            SELECT anime_id,title FROM anime_deletions WHERE completed_at IS NULL ORDER BY requested_at DESC
        """).fetchall()
        status_codes = list_codes(db, "status")
    return render_template("content.html", animes=animes, query=query, status=status,
                           pagination=pagination, deletions=deletions, status_codes=status_codes,
                           page_url=page_url("content.listing", q=query, status=status_raw or None))


@content.get("/episodes")
@permitted("content")
def episodes():
    state = request.args.get("state")
    state = state if state in {"review", "pending", "ready", "rejected"} else None
    page = parse_page(request.args.get("page"))
    with connect() as db:
        total = db.execute(f"""
            SELECT count(*) FROM episodes e JOIN animes a ON a.id=e.anime_id
            WHERE (%s::text IS NULL OR e.render_status=%s) AND {active_title_sql("a.id")}
        """, (state, state)).fetchone()[0]
        pagination = paginate(total, page)
        rows = db.cursor(row_factory=dict_row).execute(f"""
            SELECT e.id, a.title_en, a.title_fa, e.episode_num, e.render_status, e.published_at,
                   e.created_at,
                   e.intake_error IS NOT NULL AS intake_failed,
                   e.download_error IS NOT NULL AS download_failed,
                   job.kind, job.status AS job_status, job.progress_percent, job.progress_detail
            FROM episodes e JOIN animes a ON a.id=e.anime_id
            LEFT JOIN LATERAL (
                SELECT kind,status,progress_percent,progress_detail FROM jobs
                WHERE kind IN ('download','intake','translate','proofread','render')
                  AND payload->>'episode_id'=e.id::text ORDER BY id DESC LIMIT 1
            ) job ON true
            WHERE (%s::text IS NULL OR e.render_status=%s)
              AND {active_title_sql("a.id")}
            ORDER BY e.created_at DESC, e.id DESC
            LIMIT %s OFFSET %s
        """, (state, state, pagination["page_size"], pagination["offset"])).fetchall()
    return render_template("all_episodes.html", episodes=rows, state=state, pagination=pagination,
                           page_url=page_url("content.episodes", state=state))


@content.get("/anime/<int:anime_id>/detail")
@permitted("content")
def anime_detail(anime_id):
    with connect() as db:
        anime = db.cursor(row_factory=dict_row).execute(f"""
            SELECT * FROM animes WHERE id=%s AND {active_title_sql("animes.id")}
        """, (anime_id,)).fetchone()
        if anime is None:
            abort(404)
        codes = load_anime_codes(db, anime_id)
        rows = db.cursor(row_factory=dict_row).execute("""
            SELECT e.id, e.episode_num, e.render_status, e.published_at, e.created_at,
                   e.intake_error IS NOT NULL AS intake_failed,
                   e.download_error IS NOT NULL AS download_failed,
                   job.kind, job.status AS job_status, job.progress_percent, job.progress_detail
            FROM episodes e
            LEFT JOIN LATERAL (
                SELECT kind,status,progress_percent,progress_detail FROM jobs
                WHERE kind IN ('download','intake','translate','proofread','render')
                  AND payload->>'episode_id'=e.id::text ORDER BY id DESC LIMIT 1
            ) job ON true
            WHERE e.anime_id=%s ORDER BY e.episode_num DESC
        """, (anime_id,)).fetchall()
    return render_template("anime_detail.html", anime=anime, episodes=rows, codes=codes)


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
            metadata = {field: request.form.get(field, "") for field in ANIME_FIELDS
                        if field != "cover_path"}
            taxonomy = {kind: request.form.getlist(kind) for kind in KINDS}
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
                                  glossary, anime_id, metadata=metadata, taxonomy=taxonomy)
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
    taxonomy = {kind: [] for kind in KINDS}
    with connect() as db:
        if anime_id is not None:
            if deletion_requested(db, anime_id):
                return redirect(url_for("content.delete_anime", anime_id=anime_id))
            values = db.cursor(row_factory=dict_row).execute("""
                SELECT *,coalesce(synopsis_en,synopsis) AS model_synopsis FROM animes WHERE id=%s
            """, (anime_id,)).fetchone()
            if values is None:
                abort(404)
            loaded = load_anime_codes(db, anime_id)
            taxonomy = {kind: [item["value"] for item in items]
                        for kind, items in loaded.items()}
        options = code_options(db)
        links = db.execute(f"""
            SELECT target_anime_id,label FROM anime_links l WHERE anime_id=%s
            AND {active_title_sql("l.target_anime_id")} ORDER BY position
        """, (anime_id,)).fetchall()
        targets = db.execute(f"""
            SELECT id,coalesce(title_fa,title_en) FROM animes WHERE id IS DISTINCT FROM %s
            AND {active_title_sql("animes.id")} ORDER BY id DESC
        """, (anime_id,)).fetchall()
    links += [(None, "")] * min(2, MAX_LINKS - len(links))
    return render_template("anime.html", values=values, anime_id=anime_id, taxonomy=taxonomy,
                           options=options, kinds=KINDS, labels=KIND_LABELS, weekdays=WEEKDAYS,
                           links=links, targets=targets)


def rss_context(anime_id):
    with connect() as db:
        row = db.cursor(row_factory=dict_row).execute(f"""
            SELECT coalesce(title_fa,title_en) AS title, rss_url, release_day,
                   rss_pattern, rss_sample_title, rss_pattern_state
            FROM animes WHERE id=%s AND {active_title_sql("animes.id")}
        """, (anime_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@content.route("/anime/<int:anime_id>/rss", methods=("GET", "POST"))
@permitted("content")
def anime_rss(anime_id):
    context = rss_context(anime_id)
    items = None
    preview = None
    if request.method == "POST":
        action = request.form.get("action")
        if action == "fetch":
            return redirect(url_for("content.anime_rss", anime_id=anime_id, fetched="1"), code=303)
        elif action == "generate":
            sample_title = request.form.get("sample_title", "").strip()

            def submit(db):
                return onboarding.draft(db, anime_id, sample_title)

            result = change("anime_rss_pattern", anime_id, submit, lambda error: str(error)
                            if isinstance(error, ValueError) else "تولید الگو انجام نشد.")
            if result is not None:
                context = rss_context(anime_id)
                context["rss_pattern"], preview = result
                flash("الگو ساخته شد. پیش‌نمایش را بررسی و تأیید کنید.", "success")
        elif action == "activate":
            candidate = request.form.get("pattern", "")

            def submit(db):
                return onboarding.activate(db, anime_id, candidate)

            if change("anime_rss_activate", anime_id, submit, lambda error: str(error)
                      if isinstance(error, ValueError) else "فعال‌سازی الگو انجام نشد.") is not None:
                flash("الگو فعال شد؛ بررسی زمان‌بندی‌شدهٔ فید آغاز می‌شود.", "success")
                return redirect(url_for("content.anime_rss", anime_id=anime_id), code=303)
        else:
            abort(400)
    if request.args.get("fetched") == "1":
        try:
            with connect() as db:
                items = onboarding.list_items(db, anime_id)
        except ValueError as error:
            flash(str(error))
    items_pagination = None
    if items is not None:
        items_pagination = paginate(len(items), parse_page(request.args.get("page")))
        items = items[items_pagination["offset"]:items_pagination["offset"] + items_pagination["page_size"]]
    return render_template("anime_rss.html", anime_id=anime_id, info=context,
                           items=items, preview=preview, weekdays=WEEKDAYS,
                           items_pagination=items_pagination,
                           page_url=page_url("content.anime_rss", anime_id=anime_id, fetched="1"))


@content.get("/anime/<int:anime_id>/cover")
@permitted("content")
def anime_cover(anime_id):
    with connect() as db:
        row = db.execute(f"""
            SELECT cover_path FROM animes WHERE id=%s
            AND {active_title_sql("animes.id")}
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
    request.max_content_length = subtitle_upload_limit() + SUBTITLE_UPLOAD_OVERHEAD
    uploaded = None

    def submit(db):
        nonlocal uploaded
        anime_id = int(request.form.get("anime", ""))
        number = int(request.form.get("number", ""))
        magnet = request.form.get("magnet", "").strip()
        direct = request.form.get("direct", "").strip()
        file = request.files.get("subtitle_file")
        name = request.form.get("subtitle", "")
        stream = request.form.get("stream", "")
        if sum(bool(source) for source in (file and file.filename, name, stream)) > 1:
            raise IntakeError("فقط یکی از سه منبع زیرنویس را انتخاب کنید.")
        if file and file.filename:
            uploaded = store_subtitle(file)
            subtitle = uploaded
        else:
            subtitle = selected_file(name, SUBTITLE_SUFFIXES) if name else None
        if magnet or direct:
            return register(db, anime_id, number, subtitle=subtitle,
                            magnet=magnet or None, direct_url=direct or None)
        video = selected_file(request.form.get("video", ""), VIDEO_SUFFIXES)
        return register(db, anime_id, number, video, subtitle, int(stream) if stream else None)

    result = change("episode_intake", None, submit,
                    lambda error: str(error) if isinstance(error, IntakeError) else
                    "قسمت ثبت نشد. انیمه، شماره و فایل‌ها را بررسی کنید و فقط یک منبع زیرنویس انتخاب کنید.")
    if result is None:
        if uploaded:
            uploaded.unlink(missing_ok=True)
        return intake_form(request.form), 422
    flash("قسمت ثبت شده است؛ وضعیت پردازش را در همین صفحه ببینید.", "success")
    return redirect(url_for("content.episode", episode_id=result), code=303)


def intake_form(values=None):
    with connect() as db:
        animes = db.execute(f"""
            SELECT id,title_en FROM animes
            WHERE {active_title_sql("animes.id")} ORDER BY id DESC
        """).fetchall()
    return render_template("intake.html", animes=animes, files=inbox_files(), values=values or {},
                           upload_limit_mb=subtitle_upload_limit() // (1024 * 1024))


@content.get("/episode/<int:episode_id>")
@permitted("content")
def episode(episode_id):
    with connect() as db:
        info = db.execute(f"""
            SELECT a.title_en,e.episode_num,e.render_status,e.extracted_ass IS NOT NULL,
                   e.translated_ass IS NOT NULL,e.proofread_ass IS NOT NULL,
                   e.intake_error,e.published_at,e.download_state,e.download_error,e.source_origin
            FROM episodes e
            JOIN animes a ON a.id=e.anime_id WHERE e.id=%s
            AND {active_title_sql("a.id")}
        """, (episode_id,)).fetchone()
        files = dict(db.execute("SELECT height,local_path FROM renditions WHERE episode_id=%s",
                                (episode_id,)))
        state = db.execute("""
            SELECT DISTINCT ON (kind) kind,status,last_error,progress_percent,progress_detail FROM jobs
            WHERE kind IN ('download','intake','translate','proofread','render') AND payload->>'episode_id'=%s
            ORDER BY kind,id DESC
        """, (str(episode_id),)).fetchall()
    if info is None:
        abort(404)
    available = {height for height, path in files.items() if rendition_file(path)}
    return render_template("episode.html", episode_id=episode_id, info=info, available=available,
                           states={kind: (status, error, percent, detail)
                                   for kind, status, error, percent, detail in state})


@content.route("/render-settings", methods=("GET", "POST"))
@permitted("content")
def rendering_settings():
    resources = render_settings.hardware()
    with connect() as db:
        values = render_settings.current(db)
    suggested = False
    if request.method == "POST":
        if request.form.get("action") == "recommend":
            try:
                values = render_settings.recommend(resources, values)
                suggested = True
            except ValueError as error:
                flash(str(error))
        elif request.form.get("action") == "save":
            result = change("render_settings", "render", lambda db: render_settings.save(db, request.form),
                            lambda error: str(error))
            if result is not None:
                flash("تنظیمات برای رندرهای بعدی ذخیره شد.", "success")
                return redirect(url_for("content.rendering_settings"), code=303)
        else:
            abort(400)
    return render_template("render_settings.html", values=values, resources=resources,
                           presets=render_settings.PRESETS, suggested=suggested)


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


@content.post("/episode/<int:episode_id>/retry")
@permitted("content")
def retry_episode_job(episode_id):
    def submit(db):
        return retry_episode(db, episode_id)

    if change("episode_retry", episode_id, submit,
              lambda error: str(error) if isinstance(error, ValueError) else "تلاش مجدد ثبت نشد."):
        flash("قسمت دوباره در صف قرار گرفت.", "success")
    return redirect(request.referrer or url_for("content.episode", episode_id=episode_id), code=303)


@content.get("/episode/<int:episode_id>/video/<int:height>")
@permitted("content")
def video(episode_id, height):
    with connect() as db:
        row = db.execute(f"""
            SELECT r.local_path FROM renditions r JOIN episodes e ON e.id=r.episode_id
            WHERE r.episode_id=%s AND r.height=%s
            AND {active_title_sql("e.anime_id")}
        """, (episode_id, height)).fetchone()
    path = rendition_file(row[0]) if row else None
    if not path:
        abort(404)
    try:
        return send_file(path, mimetype="video/mp4", conditional=True, etag=False,
                         download_name=f"{height}.mp4")
    except FileNotFoundError:
        abort(404)


@content.route("/codes", methods=("GET", "POST"))
@permitted("content")
def codes():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            kind = request.form.get("kind", "")
            value = request.form.get("value", "")
            result = change("code_add", kind, lambda db: add_code(db, kind, value),
                            lambda error: str(error) if isinstance(error, ValueError)
                            else "کدینگ اضافه نشد.")
            if result is not None:
                flash("کدینگ اضافه شد.", "success")
        elif action == "rename":
            code_id = int(request.form.get("code_id", "0") or 0)
            value = request.form.get("value", "")
            result = change("code_rename", code_id, lambda db: rename_code(db, code_id, value),
                            lambda error: str(error) if isinstance(error, ValueError)
                            else "تغییر نام انجام نشد.")
            if result is not None:
                flash("نام کدینگ تغییر کرد.", "success")
        elif action == "move":
            code_id = int(request.form.get("code_id", "0") or 0)
            direction = request.form.get("direction", "")
            if direction not in {"up", "down"}:
                abort(400)
            change("code_move", code_id, lambda db: move_code(db, code_id, direction),
                   "جابه‌جایی کدینگ انجام نشد.")
        elif action == "delete":
            code_id = int(request.form.get("code_id", "0") or 0)
            result = change("code_delete", code_id, lambda db: delete_code(db, code_id),
                            lambda error: str(error) if isinstance(error, ValueError)
                            else "حذف کدینگ انجام نشد.")
            if result is not None:
                flash("کدینگ حذف شد.", "success")
        else:
            abort(400)
        return redirect(url_for("content.codes"), code=303)
    with connect() as db:
        groups = {kind: list_codes(db, kind) for kind in KINDS}
    return render_template("codes.html", codes=groups, kinds=KINDS, labels=KIND_LABELS)


@content.post("/translate")
@permitted("content")
def translate():
    payload = request.get_json(silent=True) or {}
    source = (payload.get("text") or "").strip()
    target = payload.get("target")
    if not source:
        return {"error": "متنی برای ترجمه وارد کنید."}, 400
    if target not in {"fa", "en"}:
        return {"error": "زبان مقصد معتبر نیست."}, 400
    try:
        text = translate_text(source, target)
    except Exception:
        return {"error": "ترجمه انجام نشد. پیکربندی مدل را بررسی کنید."}, 502
    return {"text": text}
