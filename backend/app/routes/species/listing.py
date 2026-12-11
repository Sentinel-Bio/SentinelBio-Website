"""Species search / listing."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.supabase_client import service_client

router = APIRouter(prefix="/species", tags=["species"])


@router.get("")
async def list_species(
    q: str | None = None,
    rank: str | None = None,
    kingdom: str | None = None,
    phylum: str | None = None,
    class_: str | None = None,
    order: str | None = None,
    family: str | None = None,
    genus: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Search species. All filters are ANDed together.

    Note: `class_` (with trailing underscore) is the query param `class`.
    FastAPI auto-maps it because `class` is a Python reserved word.
    """
    client = service_client()
    query = client.table("species").select("*").limit(min(limit, 500))
    if q:
        query = query.ilike("scientific_name", f"%{q}%")
    if rank:
        query = query.eq("rank", rank)

    # Taxonomy filters are JSON extractions. We use Postgres JSONB containment
    # via the `cs` operator on the taxonomy object.
    for key, val in [
        ("kingdom", kingdom),
        ("phylum", phylum),
        ("class", class_),
        ("order", order),
        ("family", family),
        ("genus", genus),
    ]:
        if val:
            # supabase-py's `contains` does jsonb @> matching
            query = query.contains("taxonomy", {key: val})

    query = query.order("updated_at", desc=True)
    return query.execute().data or []
