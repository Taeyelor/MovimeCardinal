from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
from threading import Event, Thread
from time import monotonic
from subprocess import TimeoutExpired

import psycopg
from psycopg.types.json import Jsonb

from .settings import Settings
from .health import mark


LEASE_SECONDS = 60
MAX_ATTEMPTS = 5


def job_error(job, error):
    if job.kind == "render":
        from .features.localization.render import RenderError

        if isinstance(error, TimeoutExpired):
            return f"زمان مجاز یکی از مراحل رندر ({error.timeout} ثانیه) به پایان رسید."
        if isinstance(error, RenderError):
            return str(error)[:1000] or "خطای نامشخص در رندر."
    return type(error).__name__


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    payload: dict
    attempts: int


def enqueue(connection, key, lane, kind, payload, delay=0):
    connection.execute("""
        INSERT INTO jobs (job_key, lane, kind, payload, available_at)
        VALUES (%s, %s, %s, %s, clock_timestamp() + %s * interval '1 second')
        ON CONFLICT (job_key) DO NOTHING
    """, (key, lane, kind, Jsonb(payload), delay))


def update_progress(settings, episode_id, kind, percent, detail=None):
    try:
        with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
            connection.execute("""
                UPDATE jobs SET progress_percent=%s, progress_detail=%s WHERE id=(
                    SELECT id FROM jobs WHERE kind=%s AND status='running'
                      AND payload->>'episode_id'=%s ORDER BY id DESC LIMIT 1)
            """, (max(0, min(100, int(percent))), detail, kind, str(episode_id)))
    except psycopg.Error:
        pass


def excluded_job_kinds():
    value = os.environ.get("CARDINAL_WORKER_EXCLUDE_KINDS", "")
    return tuple(kind.strip() for kind in value.split(",") if kind.strip())


def claim(connection, lane, kinds=None, exclude_kinds=None):
    connection.execute("""
        UPDATE jobs SET status = 'failed', lease_until = NULL,
            last_error = 'Lease expired on final attempt'
        WHERE lane = %s AND status = 'running' AND lease_until <= clock_timestamp()
            AND attempts >= %s
    """, (lane, MAX_ATTEMPTS))
    filters = []
    params = [lane]
    if kinds:
        filters.append(" AND kind = ANY(%s)")
        params.append(list(kinds))
    if exclude_kinds:
        filters.append(" AND NOT (kind = ANY(%s))")
        params.append(list(exclude_kinds))
    kinds_sql = "".join(filters)
    row = connection.execute(f"""
        WITH candidate AS (
            SELECT id FROM jobs WHERE lane = %s{kinds_sql} AND available_at <= clock_timestamp()
                AND (status = 'pending' OR
                    (status = 'running' AND lease_until <= clock_timestamp()))
                AND attempts < %s
            ORDER BY available_at, id FOR UPDATE SKIP LOCKED LIMIT 1
        )
        UPDATE jobs SET status = 'running', attempts = attempts + 1,
            progress_percent = NULL, progress_detail = NULL,
            lease_until = clock_timestamp() + %s * interval '1 second'
        FROM candidate WHERE jobs.id = candidate.id
        RETURNING jobs.id, jobs.kind, jobs.payload, jobs.attempts
    """, (*params, MAX_ATTEMPTS, LEASE_SECONDS)).fetchone()
    return Job(*row) if row else None


def renew(connection, job):
    return connection.execute("""
        UPDATE jobs SET lease_until = clock_timestamp() + %s * interval '1 second'
        WHERE id = %s AND attempts = %s AND status = 'running'
            AND lease_until > clock_timestamp()
    """, (LEASE_SECONDS, job.id, job.attempts)).rowcount == 1


def finish(connection, job, error=None):
    status = "done" if error is None else "pending" if job.attempts < MAX_ATTEMPTS else "failed"
    return connection.execute("""
        UPDATE jobs SET status = %s, last_error = %s, lease_until = NULL,
            available_at = clock_timestamp() + %s * interval '1 second'
        WHERE id = %s AND attempts = %s AND status = 'running'
            AND lease_until > clock_timestamp()
    """, (status, error, min(120, 2 ** job.attempts), job.id, job.attempts)).rowcount == 1


def run_workers(settings: Settings, stopped: Event, handlers: dict) -> None:
    excluded = excluded_job_kinds()

    def run_lane(lane):
        last_idle = float("-inf")
        while not stopped.is_set():
            with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
                job = claim(connection, lane, exclude_kinds=excluded)
            if not job:
                if monotonic() - last_idle >= 5:
                    mark(lane)
                    last_idle = monotonic()
                stopped.wait(0.25)
                continue
            started = monotonic()
            mark(lane, started)
            completed = Event()

            def heartbeat():
                while not completed.wait(LEASE_SECONDS / 3):
                    with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
                        if not renew(connection, job):
                            return
                    mark(lane, started)

            lease = Thread(target=heartbeat, daemon=True)
            lease.start()
            error = None
            try:
                handlers[job.kind](job.payload)
            except Exception as exc:
                error = job_error(job, exc)
            finally:
                completed.set()
                lease.join()
            with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
                finish(connection, job, error)
            mark(lane)

    lanes = ("media", "timed", "publication") if "admin_publish" in handlers else ("media", "timed")
    with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
        runners = [pool.submit(run_lane, lane) for lane in lanes]
        try:
            while not stopped.wait(0.25):
                for runner in runners:
                    if runner.done():
                        runner.result()
        finally:
            stopped.set()
