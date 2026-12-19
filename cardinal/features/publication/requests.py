from uuid import uuid4

from ...jobs import enqueue
from ..catalog.availability import active_episode, active_title_sql
from ..catalog.entries import publication_links, require_publication_links
from .operations import catalog_destination, episode_for_publication, reconcile


def targets(episode_id, anime_id):
    return (f"episode:{episode_id}:720", f"episode:{episode_id}:1080", f"anime:{anime_id}")


def list_episodes(db, ready_only):
    return db.execute(f"""
        SELECT e.id,a.title_en,e.episode_num,e.published_at
        FROM episodes e JOIN animes a ON a.id=e.anime_id
        WHERE e.render_status='ready' AND (NOT %s OR e.published_at IS NULL)
          AND {active_title_sql("a.id")} ORDER BY e.id DESC
    """, (ready_only,)).fetchall()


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


def request_publication(db, episode_id, operator_id, keep_local):
    if not active_episode(db, episode_id):
        raise ValueError("Episode is unavailable.")
    row = episode_for_publication(db, episode_id, for_update=True)
    if not row:
        raise ValueError("Approval required.")
    if row[3] or active_job(db, episode_id):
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
            {"episode_id": episode_id, "operator_id": operator_id,
             "keep_local": keep_local})


def publication_status(db, episode_id):
    info = db.execute(f"""
        SELECT e.anime_id,a.title_en,e.episode_num,e.render_status,e.published_at
        FROM episodes e JOIN animes a ON a.id=e.anime_id WHERE e.id=%s
        AND {active_title_sql("a.id")}
    """, (episode_id,)).fetchone()
    if not info:
        return None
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
    return dict(info=info, keys=keys, sent=sent, job=job,
                publication_active=bool(job and job[0] in {"pending", "running"}),
                uncertain=any(value[0] != "sent" for value in sent.values()), blockers=blockers,
                can_refresh=can_refresh, refresh_blockers=refresh_blockers,
                refresh=refresh, refresh_result=refresh_result)


def request_refresh(db, episode_id, operator_id):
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
                {"anime_id": anime_id, "operator_id": operator_id})
    return anime_id

def resolve_request(db, episode_id, slot, action, message):
    row = db.execute("SELECT anime_id FROM episodes WHERE id=%s FOR UPDATE", (episode_id,)).fetchone()
    if not row or active_job(db, episode_id):
        raise ValueError("Publication is active or the episode does not exist.")
    if (action == "absent" and message) or (action == "found" and not message):
        raise ValueError("Choose exactly one resolution.")
    key = targets(episode_id, row[0])[int(slot)]
    reconcile(db, key, int(message) if action == "found" else None)
    return key
