from math import ceil


DEFAULT_PAGE_SIZE = 20


def parse_page(raw):
    try:
        page = int(raw)
    except (TypeError, ValueError):
        return 1
    return page if page >= 1 else 1


def paginate(total, page, page_size=DEFAULT_PAGE_SIZE):
    total = max(0, int(total))
    size = max(1, int(page_size))
    pages = max(1, ceil(total / size))
    current = min(max(1, int(page)), pages)
    offset = (current - 1) * size
    return {
        "page": current,
        "pages": pages,
        "total": total,
        "page_size": size,
        "offset": offset,
        "has_prev": current > 1,
        "has_next": current < pages,
        "prev_page": current - 1,
        "next_page": current + 1,
        "start": offset + 1 if total else 0,
        "end": min(offset + size, total),
    }


def page_url(endpoint, **filters):
    from flask import url_for

    def build(page):
        params = {key: value for key, value in filters.items() if value not in (None, "")}
        params["page"] = page
        return url_for(endpoint, **params)

    return build
