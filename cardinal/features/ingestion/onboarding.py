from ..catalog.availability import active_title_sql
from ..localization.localize import model_request
from . import feed, pattern


class OnboardingError(ValueError):
    pass


def _anime(connection, anime_id):
    row = connection.execute(f"""
        SELECT rss_url, rss_sample_title, rss_pattern, rss_pattern_state
        FROM animes WHERE id=%s AND {active_title_sql("animes.id")}
    """, (anime_id,)).fetchone()
    if row is None:
        raise OnboardingError("انیمه در دسترس نیست.")
    return row


def list_items(connection, anime_id):
    rss_url = _anime(connection, anime_id)[0]
    if not rss_url:
        raise OnboardingError("ابتدا نشانی فید RSS را ثبت کنید.")
    return feed.fetch_items(rss_url)


def draft(connection, anime_id, sample_title, request=model_request):
    rss_url = _anime(connection, anime_id)[0]
    generated = pattern.generate(sample_title, request)
    items = feed.fetch_items(rss_url) if rss_url else []
    preview = pattern.preview(generated, items)
    connection.execute("""
        UPDATE animes SET rss_pattern=%s, rss_sample_title=%s, rss_pattern_state='draft'
        WHERE id=%s
    """, (generated, sample_title, anime_id))
    return generated, preview


def activate(connection, anime_id, candidate):
    sample_title = _anime(connection, anime_id)[1]
    if not sample_title:
        raise OnboardingError("ابتدا یک نمونه از فید انتخاب کنید.")
    validated = pattern.validate(candidate, sample_title)
    connection.execute("""
        UPDATE animes SET rss_pattern=%s, rss_pattern_state='active' WHERE id=%s
    """, (validated, anime_id))
    return validated
