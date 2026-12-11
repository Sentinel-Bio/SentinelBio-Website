"""Small database helpers shared by routes and jobs."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def select_all(
    page: Callable[[int, int], Any],
    *,
    page_size: int = 1000,
    max_rows: int = 500_000,
) -> list[dict[str, Any]]:
    """Read every row of a query, page by page.

    PostgREST (Supabase's REST layer) caps a single response at `max_rows` — 1000 by
    default — and does so silently: ``.limit(50000)`` still returns 1000 rows. Pass a
    function that builds the query for an inclusive row range, e.g.::

        select_all(lambda a, b: client.table("species").select("*").order("id").range(a, b))

    The query must have a stable ``order`` so pages don't overlap. Advancing by the number
    of rows actually returned keeps this correct even if the server's cap is below
    ``page_size``.
    """
    rows: list[dict[str, Any]] = []
    while len(rows) < max_rows:
        chunk = page(len(rows), len(rows) + page_size - 1).execute().data or []
        if not chunk:
            break
        rows.extend(chunk)
    return rows
