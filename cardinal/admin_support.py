from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from .admin import change, connect, permitted
from .features.support import tickets
from .pagination import page_url, paginate, parse_page


support = Blueprint("support", __name__, url_prefix="/support")


@support.get("/")
@permitted("subscriptions")
def listing():
    status = request.args.get("status")
    status = status if status in {"open", "answered", "closed"} else None
    page = parse_page(request.args.get("page"))
    with connect() as db:
        total = tickets.ticket_count(db, status)
        pagination = paginate(total, page)
        rows = tickets.list_tickets(db, status, pagination["page_size"], pagination["offset"])
    return render_template("admin_tickets.html", tickets=rows, status=status, pagination=pagination,
                           page_url=page_url("support.listing", status=status))


@support.get("/<int:ticket_id>")
@permitted("subscriptions")
def detail(ticket_id):
    with connect() as db:
        ticket, messages = tickets.ticket_detail(db, ticket_id)
    if ticket is None:
        abort(404)
    return render_template("ticket.html", ticket=ticket, messages=messages)


@support.post("/<int:ticket_id>/reply")
@permitted("subscriptions")
def reply(ticket_id):
    body = request.form.get("body", "")
    change("support_reply", ticket_id, lambda db: tickets.operator_reply(db, ticket_id, g.operator_id, body),
           lambda error: str(error) if isinstance(error, ValueError) else "پاسخ ثبت نشد.")
    return redirect(url_for("support.detail", ticket_id=ticket_id), code=303)


@support.post("/<int:ticket_id>/close")
@permitted("subscriptions")
def close(ticket_id):
    change("support_close", ticket_id, lambda db: tickets.close_ticket(db, ticket_id, g.operator_id),
           "بستن تیکت انجام نشد.")
    return redirect(url_for("support.detail", ticket_id=ticket_id), code=303)
