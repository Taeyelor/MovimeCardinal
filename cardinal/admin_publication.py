import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .admin import audit, change, connect, permitted
from .features.catalog.metadata import CatalogError
from .features.publication.requests import (
    bulk_publication_status, episode_eligibility, list_episodes, publication_eligibility,
    publication_status, request_publication, request_refresh, resolve_request,
)
from .pagination import DEFAULT_PAGE_SIZE, page_url, paginate, parse_page

publications = Blueprint("publications", __name__, url_prefix="/publication")


def listing_context():
    state = "ready" if request.form.get("state") == "ready" else None
    page = parse_page(request.form.get("page"))
    params = {"page": page}
    if state:
        params["state"] = state
    return state, page, url_for("publications.listing", **params)


def selected_episode_ids():
    ids = []
    for raw in request.form.getlist("episode_id"):
        if raw.isdigit() and int(raw) > 0 and int(raw) not in ids:
            ids.append(int(raw))
    return ids[:DEFAULT_PAGE_SIZE]


def bulk_error_reason(error):
    if isinstance(error, CatalogError):
        return str(error)
    return {
        "Episode is unavailable.": "قسمت در دسترس نیست.",
        "Approval required.": "تأیید قسمت لازم است.",
        "Reconciliation required.": "ارسال نامطمئن؛ ابتدا تعیین تکلیف کنید.",
    }.get(str(error), "وضعیت قسمت تغییر کرده است؛ صفحهٔ قسمت را بررسی کنید.")


def process_bulk_publication(db, episode_id, operator_id, label):
    try:
        with db.transaction():
            eligible, reason = publication_eligibility(db, episode_id)
            if not eligible:
                audit(db, operator_id, "publication_request", episode_id, "rejected")
                return {"ok": False, "episode_id": episode_id, "label": label, "reason": reason}
            status = request_publication(db, episode_id, operator_id, False)
            if status == "queued":
                audit(db, operator_id, "publication_request", episode_id, "ok")
                return {"ok": True, "episode_id": episode_id, "label": label}
            reason = {"published": "قبلاً منتشر شده است.",
                      "active": "کار انتشار فعال است."}.get(status, "وضعیت انتشار تغییر کرده است.")
            audit(db, operator_id, "publication_request", episode_id, "rejected")
            return {"ok": False, "episode_id": episode_id, "label": label, "reason": reason}
    except (ValueError, psycopg.IntegrityError, psycopg.DataError) as error:
        with db.transaction():
            audit(db, operator_id, "publication_request", episode_id, "rejected")
        return {"ok": False, "episode_id": episode_id, "label": label,
                "reason": bulk_error_reason(error)}


def bulk_publication_outcomes(episode_ids, operator_id):
    outcomes = []
    if not episode_ids:
        return outcomes
    with connect() as db:
        labels = dict(db.execute("""
            SELECT e.id, coalesce(a.title_fa,a.title_en,a.title_original) || ' — قسمت ' || e.episode_num
            FROM episodes e JOIN animes a ON a.id=e.anime_id
            WHERE e.id=ANY(%s)
        """, (episode_ids,)).fetchall())
        for episode_id in episode_ids:
            outcomes.append(process_bulk_publication(
                db, episode_id, operator_id, labels.get(episode_id) or f"#{episode_id}"))
    return outcomes


@publications.get("/")
@permitted("publish")
def listing():
    ready_only = request.args.get("state") == "ready"
    page = parse_page(request.args.get("page"))
    with connect() as db:
        all_episodes = list_episodes(db, ready_only)
        pagination = paginate(len(all_episodes), page)
        episodes = all_episodes[pagination["offset"]:pagination["offset"] + pagination["page_size"]]
        eligibility = episode_eligibility(db, [episode["id"] for episode in episodes])
        for episode in episodes:
            episode["eligible"], episode["reason"] = eligibility.get(
                episode["id"], (False, "قسمت در دسترس نیست."))
    selectable_count = sum(1 for episode in episodes if episode["eligible"])
    return render_template("publication.html", episodes=episodes, only_ready=ready_only,
                           pagination=pagination,
                           selectable_count=selectable_count,
                           page_url=page_url("publications.listing",
                                             state="ready" if ready_only else None))


@publications.post("/bulk/preview")
@permitted("publish")
def bulk_preview():
    state, page, back = listing_context()
    ids = selected_episode_ids()
    if not ids:
        flash("هیچ قسمتی برای انتشار انتخاب نشده است.", "error")
        return redirect(back, code=303)
    with connect() as db:
        statuses = bulk_publication_status(db, ids)
    eligible = [item for item in statuses if item["eligible"]]
    return render_template("publication_bulk.html", statuses=statuses, eligible=eligible,
                           back_url=back, state=state, page=page, only_ready=bool(state))


@publications.post("/bulk")
@permitted("publish")
def bulk_request():
    state, page, back = listing_context()
    ids = selected_episode_ids()
    outcomes = bulk_publication_outcomes(ids, g.operator_id)
    queued = [outcome for outcome in outcomes if outcome["ok"]]
    rejected = [outcome for outcome in outcomes if not outcome["ok"]]
    if queued:
        flash(f"{len(queued)} مورد در صف انتشار ثبت شد.", "success")
    if rejected:
        details = "؛ ".join(f"{outcome['label']} — {outcome['reason']}" for outcome in rejected[:5])
        more = f" و {len(rejected) - 5} مورد دیگر." if len(rejected) > 5 else ""
        flash(f"{len(rejected)} مورد رد شد: {details}{more}", "error")
    if not outcomes:
        flash("هیچ قسمتی برای ثبت انتخاب نشده بود.", "error")
    return redirect(back, code=303)


@publications.route("/<int:episode_id>", methods=("GET", "POST"))
@permitted("publish")
def episode(episode_id):
    if request.method == "POST":
        keep_local = request.form.get("keep_local") == "yes"
        change("publication_request", episode_id,
               lambda db: request_publication(db, episode_id, g.operator_id, keep_local),
               lambda error: str(error) if isinstance(error, CatalogError) else
               "انتشار ثبت نشد. تأیید قسمت و وضعیت ارسال قبلی را بررسی کنید.")
        return redirect(url_for("publications.episode", episode_id=episode_id), code=303)
    with connect() as db:
        status = publication_status(db, episode_id)
    if status is None:
        abort(404)
    return render_template("publication.html", episode_id=episode_id, **status)


@publications.post("/<int:episode_id>/refresh-catalog")
@permitted("publish")
def refresh_catalog_post(episode_id):
    change("catalog_refresh_request", None, lambda db: request_refresh(db, episode_id, g.operator_id),
           lambda error: str(error) if isinstance(error, CatalogError) else
           "به‌روزرسانی ثبت نشد. پست قطعی کاتالوگ را بررسی کنید.")
    return redirect(url_for("publications.episode", episode_id=episode_id), code=303)


@publications.post("/<int:episode_id>/reconcile")
@permitted("publish")
def resolve(episode_id):
    slot = request.form.get("target", "")
    action = request.form.get("resolution", "")
    if slot not in {"0", "1", "2"} or action not in {"found", "absent"}:
        abort(400)
    message = request.form.get("message_id", "").strip()
    change(f"publication_{action}", None,
           lambda db: resolve_request(db, episode_id, int(slot), action, message),
           "نتیجه ثبت نشد. وضعیت کار و شناسهٔ پیام را بررسی کنید.")
    return redirect(url_for("publications.episode", episode_id=episode_id), code=303)
