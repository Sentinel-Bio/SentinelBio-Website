"""Serve the tree pack (see app/taxpack): manifest, skeleton, tiles and name search.

Pack files are immutable and gzip-compressed once at build time, so they are sent as-is with a
one-year cache lifetime: a visitor downloads each tile at most once. Only the manifest (which
names the current version) is revalidated.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.config import get_settings
from app.rate_limit import limiter

router = APIRouter(prefix="/tree", tags=["tree-pack"])

_VERSION = re.compile(r"^\d{8}-\d{6}$")
_IMMUTABLE = {"Content-Encoding": "gzip", "Cache-Control": "public, max-age=31536000, immutable"}


def _root() -> Path:
    return Path(get_settings().tree_pack_dir)


def _latest() -> str:
    try:
        return json.loads((_root() / "latest.json").read_text())["version"]
    except (OSError, ValueError, KeyError) as e:
        raise HTTPException(status_code=404, detail="tree_pack_not_built") from e


def _dir(version: str) -> Path:
    if not _VERSION.match(version):  # also rules out path tricks like "../"
        raise HTTPException(status_code=404, detail="unknown_pack_version")
    d = _root() / version
    if not d.is_dir():
        raise HTTPException(status_code=404, detail="unknown_pack_version")
    return d


@router.get("/pack/manifest")
def pack_manifest() -> FileResponse:
    """What the current pack contains and where to find its files."""
    return FileResponse(
        _dir(_latest()) / "manifest.json", media_type="application/json", headers={"Cache-Control": "no-cache"}
    )


@router.get("/pack/{version}/skeleton")
def pack_skeleton(version: str) -> FileResponse:
    return FileResponse(_dir(version) / "skeleton.json.gz", media_type="application/json", headers=_IMMUTABLE)


@router.get("/pack/{version}/tiles/{taxid}")
def pack_tile(version: str, taxid: int) -> FileResponse:
    path = _dir(version) / "tiles" / f"{taxid}.json.gz"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="tile_not_found")
    return FileResponse(path, media_type="application/json", headers=_IMMUTABLE)


@router.get("/search")
@limiter.limit("240/minute")
def search(
    request: Request, q: str = Query(..., min_length=3, max_length=80), limit: int = Query(default=10, le=25)
) -> dict[str, Any]:
    """Find taxa by the start of a scientific or common name, biggest groups first."""
    d = _dir(_latest())
    ranks = json.loads((d / "manifest.json").read_text())["ranks"]
    needle = q.strip().lower()
    upper = needle[:-1] + chr(ord(needle[-1]) + 1)
    db = sqlite3.connect(f"file:{d / 'names.sqlite'}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "select name, taxid, target, tile, n, rank from names where lname >= ? and lname < ? limit 500",
            (needle, upper),
        ).fetchall()
    finally:
        db.close()
    # exact matches first, then the biggest groups; one result per taxon
    rows.sort(key=lambda r: (r[0].lower() != needle, -r[4], r[0]))
    seen: set[int] = set()
    results = []
    for name, taxid, target, tile, n, rank in rows:
        if taxid in seen:
            continue
        seen.add(taxid)
        results.append({"name": name, "taxid": taxid, "target": target, "tile": tile, "n": n, "rank": ranks[rank]})
        if len(results) >= limit:
            break
    return {"results": results}
