from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from .admin import change, connect, permitted
from .features.catalog.metadata import CatalogError
from .features.publication.requests import (
    list_episodes, publication_status, request_publication, request_refresh, resolve_request,
)
from .pagination import page_url, paginate, parse_page

publications = Blueprint("publications", __name__, url_prefix="/publication")


@publications.get("/")
@permitted("publish")
def listing():
    ready_only = request.args.get("state") == "ready"
    page = parse_page(request.args.get("page"))
    with connect() as db:
        all_episodes = list_episodes(db, ready_only)
    pagination = paginate(len(all_episodes), page)
    episodes = all_episodes[pagination["offset"]:pagination["offset"] + pagination["page_size"]]
    return render_template("publication.html", episodes=episodes, only_ready=ready_only,
                           pagination=pagination,
                           page_url=page_url("publications.listing",
                                             state="ready" if ready_only else None))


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
