"""RCSB structure search and metadata."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.auth import RequireUser
from app.rate_limit import limiter
from app.sources import rcsb

router = APIRouter(prefix="/species", tags=["species"])


@router.get("/structures/search")
@limiter.limit("30/hour")
async def search_structures(
    request: Request,
    user: RequireUser,
    gene: str = Query(..., min_length=1, max_length=20),
    limit: int = Query(default=20, le=50),
) -> list[dict[str, Any]]:
    """Search RCSB for structures matching a gene symbol."""
    return await rcsb.search_structures_by_gene(gene, limit=limit)


@router.get("/structures/{pdb_id}")
@limiter.limit("60/hour")
async def get_structure(request: Request, pdb_id: str) -> dict[str, Any]:
    meta = await rcsb.get_structure_metadata(pdb_id)
    if not meta:
        raise HTTPException(status_code=404, detail="pdb_not_found")
    return meta
