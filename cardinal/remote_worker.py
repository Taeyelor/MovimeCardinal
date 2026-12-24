"""HTTPS gateway that lends render jobs to off-site workers.

The server keeps ownership of the queue, the media and the database. A worker
authenticates with a bearer token, claims one render job, downloads the source
episode, encodes both renditions locally and uploads them back. Progress and
leases are written to the same `jobs` table the in-cluster worker uses.
"""

import hashlib
import hmac
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import psycopg

from .features.catalog.availability import active_episode
from .features.localization import render_settings
from .features.localization.render import PROFILES, RenderError, cleanup_source, validate
from .jobs import Job, claim, finish, renew


CHUNK = 1024 * 1024
MAX_JSON_BYTES = 1 << 20
PREFIXES = ("/worker-api",)
JOB_PATTERN = re.compile(r"/job/(\d+)/(source|subtitle|progress|release|fail|complete)")
OUTPUT_PATTERN = re.compile(r"/job/(\d+)/output/(\d+)")


class RemoteWorkerError(ValueError):
    pass


class WorkerAPI(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, database_url, token, media_root, max_upload):
        super().__init__(address, Handler)
        self.database_url = database_url
        self.token = token
        self.media_root = media_root
        self.max_upload = max_upload

    def connect(self):
        return psycopg.connect(self.database_url, connect_timeout=10)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "CardinalWorkerAPI"
    sys_version = ""

    @property
    def api(self) -> WorkerAPI:
        return self.server  # type: ignore[return-value]

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}", flush=True)

    def route(self):
        parts = urlsplit(self.path)
        path = parts.path
        for prefix in PREFIXES:
            if path.startswith(prefix):
                path = path[len(prefix):]
        return (path or "/"), parse_qs(parts.query)

    def authorized(self):
        header = self.headers.get("Authorization", "")
        scheme, separator, value = header.partition(" ")
        return bool(separator) and scheme.casefold() == "bearer" and hmac.compare_digest(
            value.strip(), self.api.token)

    def respond(self, status, payload=None, *, content_type="application/json"):
        if payload is None:
            body = b""
        elif isinstance(payload, bytes):
            body = payload
        else:
            body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def reject(self, status, message):
        if self.command in {"POST", "PUT"}:
            self.close_connection = True
        self.respond(status, {"error": message})

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise RemoteWorkerError("Content-Length is invalid.")
        if length < 0 or length > MAX_JSON_BYTES:
            raise RemoteWorkerError("Request body is too large.")
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            raise RemoteWorkerError("Request body is not valid JSON.") from None

    def ownership(self, connection, job_id, attempts, *, lock=False):
        row = connection.execute(f"""
            SELECT kind, payload, attempts FROM jobs
            WHERE id=%s AND attempts=%s AND status='running' AND lease_until > clock_timestamp()
            {'FOR UPDATE' if lock else ''}
        """, (job_id, attempts)).fetchone()
        if row is None or row[0] != "render":
            return None
        return Job(job_id, row[0], row[1], row[2])

    @staticmethod
    def claims(value):
        try:
            attempts = int(value[0])
        except (IndexError, TypeError, ValueError):
            raise RemoteWorkerError("The job attempt is required.") from None
        return attempts

    def work_directory(self, payload):
        return self.api.media_root / str(payload["episode_id"]) / str(payload.get("attempt", 1))

    def source_file(self, value):
        path = Path(str(value)).resolve()
        if not path.is_relative_to(self.api.media_root) or not path.is_file():
            return None
        return path

    def do_GET(self):
        path, query = self.route()
        if path == "/health":
            return self.respond(200, {"ok": True})
        if not self.authorized():
            return self.reject(401, "Unauthorized.")
        match = JOB_PATTERN.fullmatch(path)
        if not match:
            return self.reject(404, "Unknown endpoint.")
        try:
            attempts = self.claims(query.get("attempts"))
        except RemoteWorkerError as error:
            return self.reject(400, str(error))
        try:
            if match.group(2) == "source":
                return self.send_source(int(match.group(1)), attempts)
            if match.group(2) == "subtitle":
                return self.send_subtitle(int(match.group(1)), attempts)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            return
        except psycopg.Error as error:
            print(f"worker-api: {type(error).__name__}: {error}", flush=True)
            return self.reject(503, "Database is unavailable.")
        return self.reject(404, "Unknown endpoint.")

    def send_source(self, job_id, attempts):
        with self.api.connect() as connection:
            job = self.ownership(connection, job_id, attempts)
            if job is None:
                return self.reject(409, "This job is no longer assigned to you.")
            row = connection.execute("SELECT source_path FROM episodes WHERE id=%s",
                                     (job.payload["episode_id"],)).fetchone()
        path = self.source_file(row[0]) if row else None
        if path is None:
            return self.reject(410, "The source file is unavailable.")
        start, length, size = 0, path.stat().st_size, path.stat().st_size
        header = self.headers.get("Range", "").strip()
        if header:
            match = re.fullmatch(r"bytes=(\d+)-(?:\d+)?", header)
            if not match:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start = int(match.group(1))
            if start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            length = size - start
        self.send_response(206 if start else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
        self.end_headers()
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining:
                chunk = handle.read(min(CHUNK, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def send_subtitle(self, job_id, attempts):
        with self.api.connect() as connection:
            job = self.ownership(connection, job_id, attempts)
            if job is None:
                return self.reject(409, "This job is no longer assigned to you.")
            row = connection.execute("SELECT proofread_ass FROM episodes WHERE id=%s",
                                     (job.payload["episode_id"],)).fetchone()
        if not row or not row[0]:
            return self.reject(410, "The proofread subtitle is unavailable.")
        return self.respond(200, row[0].encode(), content_type="text/plain; charset=utf-8")

    def do_POST(self):
        path, _ = self.route()
        if path == "/claim":
            if not self.authorized():
                return self.reject(401, "Unauthorized.")
            try:
                self.body()
            except RemoteWorkerError as error:
                return self.reject(400, str(error))
            return self.claim_job()
        if not self.authorized():
            return self.reject(401, "Unauthorized.")
        match = JOB_PATTERN.fullmatch(path)
        if not match:
            return self.reject(404, "Unknown endpoint.")
        try:
            payload = self.body()
            attempts = self.claims([payload.get("attempts")])
        except RemoteWorkerError as error:
            return self.reject(400, str(error))
        try:
            actions = {
                "progress": self.record_progress,
                "release": self.release_job,
                "fail": self.fail_job,
                "complete": self.complete_job,
            }
            return actions[match.group(2)](int(match.group(1)), attempts, payload)
        except RemoteWorkerError as error:
            return self.reject(422, str(error))
        except psycopg.Error as error:
            print(f"worker-api: {type(error).__name__}: {error}", flush=True)
            return self.reject(503, "Database is unavailable.")

    def claim_job(self):
        with self.api.connect() as connection:
            job = claim(connection, "media", kinds=("render",))
            if job is None:
                return self.respond(200, {"job": None})
            episode_id = int(job.payload["episode_id"])
            attempt = int(job.payload.get("attempt", 1))
            settings = render_settings.current(connection)
            row = connection.execute("""SELECT source_path, proofread_ass, render_status
                                       FROM episodes WHERE id=%s""", (episode_id,)).fetchone()
            source = self.source_file(row[0]) if row else None
            if row is None or row[2] != "pending" or not row[1] or source is None:
                finish(connection, job, "این قسمت اکنون آمادهٔ واگذاری رندر نیست.")
                return self.respond(200, {"job": None})
            size = source.stat().st_size
        return self.respond(200, {"job": {
            "id": job.id, "attempts": job.attempts, "episode_id": episode_id, "attempt": attempt,
            "source_bytes": size, "settings": settings,
        }})

    def record_progress(self, job_id, attempts, payload):
        try:
            percent = max(0, min(100, int(payload.get("percent", 0))))
        except (TypeError, ValueError):
            raise RemoteWorkerError("The progress percentage is invalid.") from None
        detail = str(payload.get("detail") or "")[:200] or None
        with self.api.connect() as connection:
            job = self.ownership(connection, job_id, attempts)
            if job is None or not renew(connection, job):
                return self.reject(409, "This job is no longer assigned to you.")
            connection.execute("""UPDATE jobs SET progress_percent=%s, progress_detail=%s
                                  WHERE id=%s AND attempts=%s""", (percent, detail, job_id, attempts))
        return self.respond(200, {"ok": True})

    def release_job(self, job_id, attempts, payload):
        with self.api.connect() as connection:
            job = self.ownership(connection, job_id, attempts)
            if job is None:
                return self.reject(409, "This job is no longer assigned to you.")
            connection.execute("""UPDATE jobs SET status='pending', attempts=greatest(attempts-1, 0),
                                  lease_until=NULL, progress_percent=NULL, progress_detail=NULL
                                  WHERE id=%s AND attempts=%s AND status='running'""", (job_id, attempts))
        return self.respond(200, {"ok": True})

    def fail_job(self, job_id, attempts, payload):
        message = str(payload.get("error") or "worker failed")[:1000]
        with self.api.connect() as connection:
            job = self.ownership(connection, job_id, attempts)
            if job is None:
                return self.reject(409, "This job is no longer assigned to you.")
            finish(connection, job, message)
        return self.respond(200, {"ok": True})

    def complete_job(self, job_id, attempts, payload):
        with self.api.connect() as connection:
            with connection.transaction():
                job = self.ownership(connection, job_id, attempts, lock=True)
                if job is None:
                    return self.reject(409, "This job is no longer assigned to you.")
                episode_id = int(job.payload["episode_id"])
                directory = self.work_directory(job.payload)
                outputs = {}
                for height in PROFILES:
                    path = directory / f"{height}.mp4"
                    try:
                        validate(path, height)
                    except (RenderError, OSError, ValueError) as error:
                        return self.reject(422, f"{height}p: {error}")
                    outputs[height] = path
                if not active_episode(connection, episode_id):
                    finish(connection, job, "این قسمت برای رندر در دسترس نیست.")
                    return self.respond(200, {"ok": True, "status": "dropped"})
                status = connection.execute("SELECT render_status FROM episodes WHERE id=%s FOR UPDATE",
                                            (episode_id,)).fetchone()[0]
                if status not in {"pending", "review"}:
                    return self.reject(409, f"The episode is in state {status}.")
                if status == "pending":
                    for height, path in outputs.items():
                        connection.execute("""INSERT INTO renditions (episode_id, height, local_path)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (episode_id, height) DO UPDATE SET local_path=EXCLUDED.local_path
                        """, (episode_id, height, str(path)))
                    connection.execute("UPDATE episodes SET render_status='review' WHERE id=%s",
                                       (episode_id,))
                    cleanup_source(connection, episode_id)
                finish(connection, job)
        return self.respond(200, {"ok": True, "status": "review"})

    def do_PUT(self):
        path, query = self.route()
        if not self.authorized():
            return self.reject(401, "Unauthorized.")
        match = OUTPUT_PATTERN.fullmatch(path)
        if not match:
            return self.reject(404, "Unknown endpoint.")
        job_id, height = int(match.group(1)), int(match.group(2))
        try:
            attempts = self.claims(query.get("attempts"))
        except RemoteWorkerError as error:
            return self.reject(400, str(error))
        if height not in PROFILES:
            return self.reject(404, "Unknown rendition height.")
        try:
            return self.receive_output(job_id, attempts, height)
        except RemoteWorkerError as error:
            return self.reject(422, str(error))
        except psycopg.Error as error:
            print(f"worker-api: {type(error).__name__}: {error}", flush=True)
            return self.reject(503, "Database is unavailable.")

    def receive_output(self, job_id, attempts, height):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise RemoteWorkerError("Content-Length is invalid.") from None
        if length <= 0 or length > self.api.max_upload:
            raise RemoteWorkerError("The uploaded file size is not acceptable.")
        with self.api.connect() as connection:
            job = self.ownership(connection, job_id, attempts)
            if job is None:
                return self.reject(409, "This job is no longer assigned to you.")
            directory = self.work_directory(job.payload)
        directory.mkdir(parents=True, exist_ok=True)
        part = directory / f".{height}.part"
        target = directory / f"{height}.mp4"
        digest = hashlib.sha256()
        remaining = length
        with part.open("wb") as handle:
            while remaining:
                chunk = self.rfile.read(min(CHUNK, remaining))
                if not chunk:
                    raise RemoteWorkerError("The upload was interrupted.")
                digest.update(chunk)
                handle.write(chunk)
                remaining -= len(chunk)
        part.replace(target)
        return self.respond(200, {"ok": True, "bytes": length, "sha256": digest.hexdigest()})


def run(database_url, bind, token, media_root, max_upload):
    if len(token) < 32:
        raise RemoteWorkerError("Set CARDINAL_REMOTE_WORKER_TOKEN to at least 32 characters.")
    host, separator, port = bind.rpartition(":")
    if not separator:
        raise RemoteWorkerError("Bind the worker API as host:port.")
    root = Path(media_root).resolve()
    if not root.is_dir():
        raise RemoteWorkerError(f"Media directory does not exist: {root}")
    api = WorkerAPI((host or "127.0.0.1", int(port)), database_url, token, root, max_upload)
    print(f"remote-worker: serving {root} on {host or '127.0.0.1'}:{port}", flush=True)
    api.serve_forever()


def check(host, port):
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://{host}:{port}/worker-api/health", timeout=5) as reply:
            return reply.status == 200
    except (OSError, ValueError, urllib.error.URLError):
        return False
