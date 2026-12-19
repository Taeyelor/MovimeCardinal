from uuid import uuid4

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from .admin import change, connect, permitted
from .anime_access import active_episode
from .catalog import publication_links, require_publication_links
from .intake import IntakeError
from .jobs import enqueue
from .publication import catalog_destination, reconcile

publications = Blueprint("publications", __name__, url_prefix="/publication")


def targets(episode_id, anime_id):
    return (f"episode:{episode_id}:720", f"episode:{episode_id}:1080", f"anime:{anime_id}")


@publications.get("/")
@permitted("publish")
def listing():
    state = request.args.get("state") == "ready"
    with connect() as db:
        episodes = db.execute("""
            SELECT e.id,a.title_en,e.episode_num,e.published_at
            FROM episodes e JOIN animes a ON a.id=e.anime_id
            WHERE e.render_status='ready' AND (NOT %s OR e.published_at IS NULL)
              AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=a.id) ORDER BY e.id DESC
        """, (state,)).fetchall()
    return render_template("publication.html", episodes=episodes, only_ready=state)


def active_job(db, episode_id):
    return db.execute("""
        SELECT 1 FROM jobs WHERE kind='admin_publish' AND payload->>'episode_id'=%s
        AND status IN ('pending','running')
    """, (str(episode_id),)).fetchone() is not None


def catalog_blockers(db, anime_id):
    try:
        chat_id = catalog_destination()
    except ValueError:
        return ["کانال کاتالوگ تنظیم نشده است."]
    return publication_links(db, anime_id, chat_id)[1]


def refresh_job(db, anime_id):
    return db.execute("""
        SELECT status FROM jobs WHERE kind='admin_catalog_refresh' AND payload->>'anime_id'=%s
        ORDER BY id DESC LIMIT 1
    """, (str(anime_id),)).fetchone()


def confirmed_catalog(db, anime_id):
    chat_id = catalog_destination()
    return db.execute("""
        SELECT message_id FROM telegram_publications
        WHERE publication_key=%s AND chat_id=%s AND state='sent'
    """, (f"anime:{anime_id}", chat_id)).fetchone()


@publications.route("/<int:episode_id>", methods=("GET", "POST"))
@permitted("publish")
def episode(episode_id):
    if request.method == "POST":
        def queue(db):
            if not active_episode(db, episode_id):
                raise ValueError("Episode is unavailable.")
            row = db.execute("SELECT anime_id,render_status,published_at FROM episodes WHERE id=%s FOR UPDATE",
                             (episode_id,)).fetchone()
            if not row or row[1] != "ready":
                raise ValueError("Approval required.")
            if row[2] or active_job(db, episode_id):
                return
            if db.execute("""
                SELECT 1 FROM telegram_publications WHERE publication_key=ANY(%s) AND state<>'sent'
            """, (list(targets(episode_id, row[0])),)).fetchone():
                raise ValueError("Reconciliation required.")
            if not db.execute("""
                SELECT 1 FROM telegram_publications WHERE publication_key=%s AND state='sent'
            """, (f"anime:{row[0]}",)).fetchone():
                require_publication_links(db, row[0], catalog_destination())
            enqueue(db, f"admin-publish:{episode_id}:{uuid4()}", "publication", "admin_publish",
                    {"episode_id": episode_id, "operator_id": g.operator_id,
                     "keep_local": request.form.get("keep_local") == "yes"})

        change("publication_request", episode_id, queue,
               lambda error: str(error) if isinstance(error, IntakeError) else
               "انتشار ثبت نشد. تأیید قسمت و وضعیت ارسال قبلی را بررسی کنید.")
        return redirect(url_for("publications.episode", episode_id=episode_id), code=303)
    with connect() as db:
        info = db.execute("""
            SELECT e.anime_id,a.title_en,e.episode_num,e.render_status,e.published_at
            FROM episodes e JOIN animes a ON a.id=e.anime_id WHERE e.id=%s
            AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=a.id)
        """, (episode_id,)).fetchone()
        if not info:
            abort(404)
        keys = list(targets(episode_id, info[0]))
        sent = {key: (state, chat, message) for key, state, chat, message in db.execute("""
            SELECT publication_key,state,chat_id,message_id FROM telegram_publications WHERE publication_key=ANY(%s)
        """, (keys,))}
        job = db.execute("""
            SELECT status,last_error FROM jobs WHERE kind='admin_publish' AND payload->>'episode_id'=%s
            ORDER BY id DESC LIMIT 1
        """, (str(episode_id),)).fetchone()
        blockers = [] if sent.get(keys[2], (None,))[0] == "sent" else catalog_blockers(db, info[0])
        try:
            can_refresh = bool(confirmed_catalog(db, info[0]))
        except ValueError:
            can_refresh = False
        refresh_blockers = catalog_blockers(db, info[0]) if can_refresh else []
        refresh = refresh_job(db, info[0]) if can_refresh else None
        refresh_result = db.execute("""
            SELECT outcome FROM admin_audit WHERE action='catalog_refresh_result' AND subject=%s
            ORDER BY id DESC LIMIT 1
        """, (str(info[0]),)).fetchone() if refresh else None
    return render_template("publication.html", episode_id=episode_id, info=info, keys=keys,
                           sent=sent, job=job, publication_active=bool(job and job[0] in {"pending", "running"}),
                           uncertain=any(value[0] != "sent" for value in sent.values()), blockers=blockers,
                           can_refresh=can_refresh, refresh_blockers=refresh_blockers,
                           refresh=refresh, refresh_result=refresh_result)


@publications.post("/<int:episode_id>/refresh-catalog")
@permitted("publish")
def refresh_catalog_post(episode_id):
    def queue(db):
        if not active_episode(db, episode_id):
            raise ValueError("Episode is unavailable.")
        record = db.execute("""
            SELECT a.id FROM episodes e JOIN animes a ON a.id=e.anime_id
            WHERE e.id=%s FOR UPDATE OF a
        """, (episode_id,)).fetchone()
        if not record or not confirmed_catalog(db, record[0]):
            raise ValueError("A confirmed catalog post is required.")
        anime_id = record[0]
        require_publication_links(db, anime_id, catalog_destination())
        current = refresh_job(db, anime_id)
        if not current or current[0] not in {"pending", "running"}:
            enqueue(db, f"catalog-refresh:{anime_id}:{uuid4()}", "publication", "admin_catalog_refresh",
                    {"anime_id": anime_id, "operator_id": g.operator_id})
        return anime_id

    change("catalog_refresh_request", None, queue, lambda error: str(error)
           if isinstance(error, IntakeError) else "به‌روزرسانی ثبت نشد. پست قطعی کاتالوگ را بررسی کنید.")
    return redirect(url_for("publications.episode", episode_id=episode_id), code=303)


@publications.post("/<int:episode_id>/reconcile")
@permitted("publish")
def resolve(episode_id):
    slot = request.form.get("target", "")
    action = request.form.get("resolution", "")
    if slot not in {"0", "1", "2"} or action not in {"found", "absent"}:
        abort(400)

    def record(db):
        row = db.execute("SELECT anime_id FROM episodes WHERE id=%s FOR UPDATE", (episode_id,)).fetchone()
        if not row or active_job(db, episode_id):
            raise ValueError("Publication is active or the episode does not exist.")
        message = request.form.get("message_id", "").strip()
        if (action == "absent" and message) or (action == "found" and not message):
            raise ValueError("Choose exactly one resolution.")
        key = targets(episode_id, row[0])[int(slot)]
        reconcile(db, key, int(message) if action == "found" else None)
        return key

    change(f"publication_{action}", None, record,
           "نتیجه ثبت نشد. وضعیت کار و شناسهٔ پیام را بررسی کنید.")
    return redirect(url_for("publications.episode", episode_id=episode_id), code=303)
