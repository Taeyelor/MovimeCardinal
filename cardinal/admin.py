from functools import wraps
from ipaddress import ip_address
from os import environ
from uuid import UUID, uuid4
from .features.catalog.availability import active_title_sql

import psycopg
from flask import Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

PERMISSIONS = ("content", "publish", "subscriptions")


def connect():
    return psycopg.connect(current_app.config["CARDINAL_SETTINGS"].database_url, connect_timeout=5)


def audit(db, operator_id, action, subject, outcome):
    db.execute("""
        INSERT INTO admin_audit(operator_id, action, subject, outcome) VALUES (%s,%s,%s,%s)
    """, (operator_id, action, str(subject), outcome))


def change(action, subject, operation, failure="این عملیات انجام نشد. اطلاعات و وضعیت را بررسی کنید.",
           *, use_result_subject=False):
    with connect() as db:
        try:
            with db.transaction():
                result = operation(db)
                audit_subject = result if result is not None and (subject is None or use_result_subject) else subject
                audit(db, g.operator_id, action, audit_subject or "-", "ok")
        except (ValueError, psycopg.IntegrityError, psycopg.DataError) as error:
            audit(db, g.operator_id, action, subject or "-", "rejected")
            flash(failure(error) if callable(failure) else failure)
            return None
    return result


def permitted(permission):
    def decorate(view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if permission not in g.permissions:
                abort(403)
            return view(*args, **kwargs)
        return guarded
    return decorate


def set_operator(settings, username, permissions=None, password=None):
    username = username.strip().casefold()
    if not 1 <= len(username) <= 80:
        raise ValueError("Operator username must contain 1–80 characters.")
    with psycopg.connect(settings.database_url, connect_timeout=5) as db:
        if password is None:
            row = db.execute("UPDATE admin_operators SET active=false WHERE username=%s RETURNING id",
                             (username,)).fetchone()
            if row is None:
                raise ValueError("Operator not found.")
            action = "operator_disable"
        else:
            if not 12 <= len(password) <= 256 or not permissions or not set(permissions) <= set(PERMISSIONS):
                raise ValueError("Use a password of 12–256 characters and at least one valid permission.")
            row = db.execute("""
                INSERT INTO admin_operators(username,password_hash,permissions) VALUES (%s,%s,%s)
                ON CONFLICT (username) DO UPDATE SET password_hash=excluded.password_hash,
                    permissions=excluded.permissions, active=true RETURNING id
            """, (username, generate_password_hash(password), list(permissions))).fetchone()
            action = "operator_configure"
        db.execute("DELETE FROM admin_sessions WHERE operator_id=%s", (row[0],))
        return action


def create_app(settings):
    secret = environ.get("CARDINAL_ADMIN_SECRET", "")
    if len(secret) < 32:
        raise ValueError("Set CARDINAL_ADMIN_SECRET to a random value of at least 32 characters.")
    app = Flask(__name__, template_folder="admin_templates", static_folder="admin_static")
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_NAME="cardinal_operator",
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=environ.get("CARDINAL_ADMIN_LOCAL_HTTP") != "1",
        TRUSTED_HOSTS=environ.get("CARDINAL_ADMIN_HOSTS", "127.0.0.1,localhost").split(","),
        MAX_CONTENT_LENGTH=128 * 1024,
        CARDINAL_SETTINGS=settings,
    )
    CSRFProtect(app)
    dummy_password_hash = generate_password_hash(uuid4().hex)

    @app.before_request
    def authenticated():
        if request.endpoint in {"login", "static", "readiness", None}:
            return
        token = session.get("operator_session")
        row = None
        if token:
            with connect() as db:
                row = db.execute("""
                    SELECT o.id, o.permissions, o.username FROM admin_sessions s
                    JOIN admin_operators o ON o.id=s.operator_id
                    WHERE s.token=%s AND s.expires_at > now() AND o.active
                """, (UUID(token),)).fetchone()
        if not row:
            session.clear()
            if request.endpoint == "home":
                return redirect(url_for("login"))
            abort(401)
        g.operator_id, g.permissions, g.username = row

    @app.url_value_preprocessor
    def allow_cover_upload(endpoint, values):
        if endpoint == "content.anime" and request.method == "POST":
            from .features.catalog.covers import MAX_COVER_BYTES
            request.max_content_length = MAX_COVER_BYTES + 128 * 1024

    @app.after_request
    def private_response(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.get("/")
    def home():
        queues = {}
        master_sun = 0
        master_usd = None
        active = active_title_sql("episodes.anime_id")
        queries = {
            "content": f"SELECT count(*) FROM episodes WHERE render_status='review' AND {active}",
            "publish": f"""SELECT count(*) FROM episodes
                WHERE render_status='ready' AND published_at IS NULL AND {active}""",
            "subscriptions": "SELECT count(*) FROM trx_transfers WHERE disposition='review'",
        }
        with connect() as db:
            for permission, sql in queries.items():
                if permission in g.permissions:
                    queues["payments" if permission == "subscriptions" else permission] = db.execute(sql).fetchone()[0]
            if "subscriptions" in g.permissions:
                from .features.subscriptions import wallet_ops

                master_sun = wallet_ops.master_balance(db)
                master_usd = wallet_ops.usd_value(master_sun)
        return render_template("home.html", queues=queues,
                               master_sun=master_sun, master_usd=master_usd)

    @app.route("/login", methods=("GET", "POST"))
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip().casefold()
            password = request.form.get("password", "")
            with connect() as db:
                failures, expired = db.execute("""
                    SELECT failures, started_at <= clock_timestamp() - interval '5 minutes'
                    FROM admin_login_limit FOR UPDATE
                """).fetchone()
                if expired:
                    db.execute("UPDATE admin_login_limit SET started_at=clock_timestamp(), failures=0")
                    failures = 0
                if failures >= 20:
                    return render_template("login.html", error="چند دقیقه صبر کنید و دوباره تلاش کنید."), 429
                record = db.execute("""
                    SELECT id,password_hash FROM admin_operators WHERE username=%s AND active FOR SHARE
                """, (username,)).fetchone() if len(username) <= 80 else None
                verified = len(password) <= 256 and check_password_hash(
                    record[1] if record else dummy_password_hash, password
                )
                if not verified or record is None:
                    db.execute("UPDATE admin_login_limit SET failures=failures+1")
                    if record:
                        audit(db, record[0], "login", record[0], "rejected")
                    return render_template("login.html", error="نام کاربری یا رمز عبور درست نیست."), 401
                db.execute("DELETE FROM admin_sessions WHERE expires_at <= now() OR token::text=%s",
                           (session.get("operator_session"),))
                token = uuid4()
                db.execute("INSERT INTO admin_sessions VALUES (%s,%s,now()+interval '8 hours')",
                           (token, record[0]))
                audit(db, record[0], "login", record[0], "ok")
            session.clear()
            session["operator_session"] = str(token)
            return redirect(url_for("home"), code=303)
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        with connect() as db:
            db.execute("DELETE FROM admin_sessions WHERE token=%s", (UUID(session["operator_session"]),))
            audit(db, g.operator_id, "logout", g.operator_id, "ok")
        session.clear()
        return redirect(url_for("login"), code=303)

    from .admin_content import content
    from .admin_publication import publications
    from .admin_subscriptions import subscriptions
    from .admin_support import support
    from .admin_wallets import wallets

    app.register_blueprint(content)
    app.register_blueprint(publications)
    app.register_blueprint(subscriptions)
    app.register_blueprint(support)
    app.register_blueprint(wallets)

    @app.get("/health/ready")
    def readiness():
        try:
            with connect() as db:
                db.execute("SELECT 1")
        except psycopg.Error:
            return "", 503
        return "", 204

    return app


def serve(settings, port):
    from waitress import serve as run

    if not 1 <= port <= 65535:
        raise ValueError("Choose a port between 1 and 65535.")
    from .db import check_database

    check_database(settings)
    proxy = str(ip_address(environ.get("CARDINAL_ADMIN_TRUSTED_PROXY", "127.0.0.1")))
    run(create_app(settings), host=environ.get("CARDINAL_ADMIN_BIND", "127.0.0.1"),
        port=port, max_request_body_size=128 * 1024,
        trusted_proxy=proxy, trusted_proxy_headers={"x-forwarded-proto"})
