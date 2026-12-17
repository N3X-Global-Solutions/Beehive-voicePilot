"""Lists a page at a time, with a cursor instead of an offset.

A cursor is the last row's sort key (e.g. its created time and id), so the next page starts right
after that row: no row is repeated or skipped while new rows arrive at the top, and the query is an
index walk however deep the page. Lists respond {items, next_cursor} (next_cursor null on the last
page), plus whatever else the first page carries (a total, counts).

ids=a,b,c on a list fetches just those rows, if they still match its filters: how a page refreshes
the rows a live update says changed (app.core.events).
"""

import base64
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import and_, or_

PAGE_SIZE = 50
MAX_IDS = 100


def page_size(limit: int, most: int = 200) -> int:
    return max(1, min(limit, most))


def id_list(ids: str) -> list[str]:
    return [i for i in ids.split(",") if i][:MAX_IDS]


def encode(*parts: str) -> str:
    return base64.urlsafe_b64encode("|".join(parts).encode()).decode().rstrip("=")


def decode(cursor: str, count: int) -> list[str]:
    try:  # validate: characters outside the alphabet are refused, not skipped
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        parts = raw.decode().split("|")
    except ValueError as exc:  # bad base64 or UTF-8 (binascii.Error is a ValueError)
        raise HTTPException(400, "Invalid cursor: load the list again.") from exc
    if len(parts) != count or not all(parts):
        raise HTTPException(400, "Invalid cursor: load the list again.")
    return parts


def time_cursor(when: datetime, row_id: str) -> str:
    """The cursor after a row of a newest-first list."""
    return encode(when.isoformat(), row_id)


def older_than(time_column, id_column, cursor: str):
    """Rows after the cursor in a list sorted by (time, id), newest first."""
    started, row_id = decode(cursor, 2)
    try:
        when = datetime.fromisoformat(started)
    except ValueError as exc:
        raise HTTPException(400, "Invalid cursor: load the list again.") from exc
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return or_(time_column < when, and_(time_column == when, id_column < row_id))


def page_of(rows: list, limit: int, cursor_of) -> tuple[list, str | None]:
    """rows fetched with limit + 1: the page, and the cursor for the next one (None on the last)."""
    page = rows[:limit]
    return page, (cursor_of(page[-1]) if len(rows) > limit else None)
