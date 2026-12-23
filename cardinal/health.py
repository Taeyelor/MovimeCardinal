import json
import os
import sys
from pathlib import Path
from time import monotonic
from urllib.request import Request, urlopen


WORKER_LIMITS = {"media": 10800, "timed": 240, "publication": 900}


def mark(component, started=None):
    directory = os.environ.get("CARDINAL_HEALTH_DIR")
    if not directory:
        return
    path = Path(directory) / component
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps([monotonic(), started]), encoding="utf-8")
    temporary.replace(path)


def fresh(component, max_silence, max_work=None):
    path = Path(os.environ["CARDINAL_HEALTH_DIR"]) / component
    try:
        updated, started = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    now = monotonic()
    return (0 <= now - updated <= max_silence
            and (started is None or max_work is None or now - started <= max_work))


def check(component):
    if component == "panel":
        request = Request("http://127.0.0.1:8088/health/ready",
                          headers={"Host": os.environ["CARDINAL_ADMIN_HOSTS"]})
        with urlopen(request, timeout=6) as response:
            return response.status == 204

    import psycopg
    from .db import check_database
    from .settings import Settings

    settings = Settings.from_env()
    check_database(settings)
    if component == "bot":
        if not fresh("bot", int(os.environ.get("CARDINAL_BOT_MAX_POLL_AGE", "90"))):
            print("Bot polling is stale.", file=sys.stderr)
            return False
        return True

    max_silence = int(os.environ.get("CARDINAL_WORKER_MAX_SILENCE", "75"))
    unhealthy = [
        lane for lane, default in WORKER_LIMITS.items()
        if not fresh(lane, max_silence, int(os.environ.get(f"CARDINAL_{lane.upper()}_MAX_SECONDS", default)))
    ]
    if unhealthy:
        print("Stalled worker lanes:", ", ".join(unhealthy), file=sys.stderr)
    excluded = tuple(
        kind.strip()
        for kind in os.environ.get("CARDINAL_WORKER_EXCLUDE_KINDS", "").split(",")
        if kind.strip()
    )
    excluded_sql = " AND NOT (kind = ANY(%s))" if excluded else ""
    queue_params = [int(os.environ.get("CARDINAL_QUEUE_MAX_AGE", "3600"))]
    if excluded:
        queue_params.append(list(excluded))
    with psycopg.connect(settings.database_url, connect_timeout=5, options="-c statement_timeout=5000") as db:
        for lane, failed, overdue in db.execute(f"""
            SELECT lane, count(*) FILTER (WHERE status = 'failed'),
                count(*) FILTER (WHERE (
                    (status = 'pending' AND available_at < clock_timestamp() - %s * interval '1 second')
                    OR (status = 'running' AND lease_until < clock_timestamp() - interval '75 seconds')))
            FROM jobs WHERE status IN ('failed', 'pending', 'running'){excluded_sql} GROUP BY lane
        """, queue_params):
            if failed or overdue:
                print(f"{lane}: {failed} failed, {overdue} overdue", file=sys.stderr)
            if overdue:
                unhealthy.append(lane)
    return not unhealthy


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {"panel", "bot", "worker"}:
        raise SystemExit("Usage: python -m cardinal.health {panel|bot|worker}")
    component = sys.argv[1]
    try:
        healthy = check(component)
    except Exception as error:
        raise SystemExit(f"{component} readiness check failed ({type(error).__name__}).") from None
    raise SystemExit(0 if healthy else 1)


if __name__ == "__main__":
    main()
