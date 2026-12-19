import psycopg

from .operations import publish, refresh_catalog
from ...telegram import TelegramRejected, TelegramUncertain


def run_publication(settings, payload, api=None):
    parameters = (payload["operator_id"], str(payload["episode_id"]))
    outcome = "published"
    try:
        publish(settings, payload["episode_id"], keep_local=payload["keep_local"], api=api)
    except TelegramUncertain:
        outcome = "needs_review"
    except Exception:
        outcome = "failed"
        raise
    finally:
        with psycopg.connect(settings.database_url) as db:
            db.execute("""
                INSERT INTO admin_audit(operator_id,subject,action,outcome)
                VALUES (%s,%s,'publication_result',%s)
            """, (*parameters, outcome))


def run_catalog_refresh(settings, payload, api=None):
    outcome = "updated"
    try:
        refresh_catalog(settings, payload["anime_id"], api=api)
    except TelegramUncertain:
        outcome = "needs_review"
    except (ValueError, TelegramRejected):
        outcome = "failed"
    except Exception:
        outcome = "failed"
        raise
    finally:
        with psycopg.connect(settings.database_url) as db:
            db.execute("""
                INSERT INTO admin_audit(operator_id,subject,action,outcome)
                VALUES (%s,%s,'catalog_refresh_result',%s)
            """, (payload["operator_id"], str(payload["anime_id"]), outcome))
