"""Tree of life: nested tree, subtrees, cached layout and cache invalidation."""
from __future__ import annotations

import re
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.db import select_all
from app.rate_limit import limiter
from app.sources import wikipedia
from app.supabase_client import service_client
from app.tree_layout import layout as build_layout

router = APIRouter(prefix="/species", tags=["species"])


async def invalidate_tree_cache() -> None:
    client = service_client()
    client.table("tree_layouts").delete().neq("cache_key", "").execute()


@router.get("/tree")
async def get_tree(root: str = "Eukaryota") -> dict[str, Any]:
    """Build a hierarchical tree from all species currently in our DB.

    We walk each species's `taxonomy` field (a rank→name map) and construct
    a tree rooted at the given name. Returns nested {name, rank, taxid?, children}.
    """
    client = service_client()
    species = select_all(
        lambda a, b: client.table("species")
        .select("scientific_name, rank, ncbi_tax_id, taxonomy")
        .order("ncbi_tax_id")
        .range(a, b)
    )

    RANK_ORDER = [
        "domain", "superkingdom", "kingdom", "subkingdom",
        "phylum", "subphylum", "class", "subclass",
        "superorder", "order", "suborder", "infraorder",
        "superfamily", "family", "subfamily",
        "tribe", "subtribe", "genus", "subgenus",
        "species", "subspecies",
    ]

    # First pass: build a name → {rank, taxid} map for every named taxon we
    # encounter, from lineages and from the species records themselves.
    info: dict[str, dict[str, Any]] = {}

    def register(name: str, rank: str | None, taxid: int | None = None):
        if not name:
            return
        slot = info.setdefault(name, {"rank": rank, "taxid": taxid, "children": set()})
        if rank and not slot.get("rank"):
            slot["rank"] = rank
        if taxid and not slot.get("taxid"):
            slot["taxid"] = taxid

    # Parent linkage — a name's parent is the next-coarser rank in its lineage.
    def parent_of(lineage_entries: list[tuple[str, str]], idx: int) -> str | None:
        if idx == 0:
            return None
        return lineage_entries[idx - 1][1]  # name of previous (coarser) rank

    for sp in species:
        tax = sp.get("taxonomy") or {}
        # Build an ordered lineage [(rank, name), ...]
        entries = [
            (rank, name)
            for rank, name in tax.items()
            if rank in RANK_ORDER and name
        ]
        entries.sort(key=lambda p: RANK_ORDER.index(p[0]))

        # Register each ancestor and link to its parent.
        for i, (rank, name) in enumerate(entries):
            register(name, rank)
            parent = parent_of(entries, i)
            if parent and parent != name:
                info[parent]["children"].add(name)
        # Register the species itself.
        sp_name = sp["scientific_name"]
        register(sp_name, sp.get("rank") or "species", sp.get("ncbi_tax_id"))
        if entries and entries[-1][1] != sp_name:
            info[entries[-1][1]]["children"].add(sp_name)

    # Find the root by name.
    if root not in info:
        # Nothing in the DB below this root.
        return {"name": root, "rank": None, "taxid": None, "children": []}

    def build(name: str, visited: set[str]) -> dict[str, Any]:
        if name in visited:
            # Cycle — stop descending.
            return {
                "name": name,
                "rank": info.get(name, {}).get("rank"),
                "taxid": info.get(name, {}).get("taxid"),
                "children": [],
            }
        visited = visited | {name}  # new set, don't mutate caller's
        node = info[name]
        children = [build(c, visited) for c in sorted(node["children"]) if c != name]
        return {
            "name": name,
            "rank": node.get("rank"),
            "taxid": node.get("taxid"),
            "children": children,
        }

    return build(root, set())

@router.get("/{taxid}/subtree")
async def get_subtree(taxid: int) -> dict[str, Any]:
    """Same as /tree but rooted at an arbitrary taxon's scientific name."""
    client = service_client()
    root_row = (
        client.table("species")
        .select("scientific_name")
        .eq("ncbi_tax_id", taxid)
        .maybe_single()
        .execute()
    )
    if not root_row or not root_row.data:
        return {"name": str(taxid), "rank": None, "taxid": taxid, "children": []}
    return await get_tree(root=root_row.data["scientific_name"])  # reuse

@router.get("/tree/layout")
async def get_tree_layout(
    root_taxid: int | None = Query(default=None),
) -> dict[str, Any]:
    """Return all nodes in the tree with pre-computed 2D positions.

    If `root_taxid` is given, filter to descendants of that taxon and
    re-center positions so the subtree root sits at (0, 0).
    """
    client = service_client()

    # Cache key depends on root_taxid so different subtrees don't collide.
    cache_key = "full" if root_taxid is None else f"sub-{root_taxid}"
    cached = (
        client.table("tree_layouts")
        .select("data, computed_at")
        .eq("cache_key", cache_key)
        .maybe_single()
        .execute()
    )
    if cached and cached.data:
        return cached.data["data"]

    # Build the nested tree (LUCA-rooted), then run the radial layout over it.
    full_tree = await _build_full_tree()
    nodes = build_layout(full_tree)

    # If no subtree requested, return / cache the full tree.
    if root_taxid is None:
        client.table("tree_layouts").upsert(
            {"cache_key": cache_key, "data": {"nodes": nodes}}
        ).execute()
        return {"nodes": nodes}

    # Subtree: walk descendants of root_taxid and filter.
    by_taxid = {n["taxid"]: n for n in nodes if n.get("taxid") is not None}
    root_node = by_taxid.get(root_taxid)
    if not root_node:
        raise HTTPException(status_code=404, detail="root_taxid_not_in_tree")

    children_by_parent: dict[int, list[int]] = {}
    for n in nodes:
        pt = n.get("parent_taxid")
        if pt is None:
            continue
        children_by_parent.setdefault(pt, []).append(n["taxid"])

    keep: set[int] = {root_taxid}
    stack = [root_taxid]
    while stack:
        t = stack.pop()
        for c in children_by_parent.get(t, []):
            if c not in keep:
                keep.add(c)
                stack.append(c)

    # Re-center positions at the subtree root, adjust depths, and cut the
    # subtree root's parent so it appears as the new root.
    rx = root_node["x"]
    ry = root_node["y"]
    root_depth = root_node["depth"]

    filtered = []
    for n in nodes:
        if n.get("taxid") not in keep:
            continue
        # Copy to avoid mutating the cached full-tree nodes.
        adjusted = dict(n)
        adjusted["x"] = n["x"] - rx
        adjusted["y"] = n["y"] - ry
        adjusted["depth"] = n["depth"] - root_depth
        if adjusted["taxid"] == root_taxid:
            adjusted["parent_taxid"] = None
        filtered.append(adjusted)

    payload = {"nodes": filtered}

    # Cache the subtree result.
    client.table("tree_layouts").upsert(
        {"cache_key": cache_key, "data": payload}
    ).execute()

    return payload

async def _build_full_tree() -> dict[str, Any]:
    """Construct a nested tree dict rooted at LUCA ('cellular organisms'),
    keyed by NCBI TaxID.

    Every internal node has a real taxid because we pull them from species
    lineages (which store them now).
    """
    client = service_client()
    # Page through the table: one request returns at most 1000 rows (see app.db.select_all).
    species = select_all(
        lambda a, b: client.table("species")
        .select("scientific_name, rank, ncbi_tax_id, taxonomy, data")
        .order("ncbi_tax_id")
        .range(a, b)
    )

    # Node info keyed by taxid.
    # Unknown-taxid ancestors (from old data) get negative synthetic IDs.
    info: dict[int, dict[str, Any]] = {}
    name_to_id: dict[str, int] = {}
    next_synthetic = -1

    def register(
        taxid: int | None,
        name: str,
        rank: str | None,
    ) -> int:
        nonlocal next_synthetic
        if taxid is not None:
            key = taxid
        elif name in name_to_id:
            key = name_to_id[name]
        else:
            key = next_synthetic
            next_synthetic -= 1
            name_to_id[name] = key

        if key not in info:
            info[key] = {
                "taxid": taxid if taxid is not None else None,
                "name": name,
                "rank": rank,
                "children": set(),
            }
        else:
            slot = info[key]
            if rank and not slot.get("rank"):
                slot["rank"] = rank
            if taxid is not None and slot.get("taxid") is None:
                slot["taxid"] = taxid
        return key

    # Root: LUCA.
    LUCA = 131567
    register(LUCA, "cellular organisms", "root")

    # (name, rank) -> real TaxID, learned from rows that carry a full lineage. Rows that only
    # have the flat rank->name map reuse these ids instead of creating duplicate nodes.
    known: dict[tuple[str, str], int] = {}
    for sp in species:
        for entry in (sp.get("data") or {}).get("lineage") or []:
            if entry.get("taxid") and entry.get("name") and entry.get("rank"):
                known[(entry["name"], entry["rank"])] = entry["taxid"]

    RANK_ORDER = [
        "superkingdom", "kingdom", "subkingdom",
        "phylum", "subphylum", "class", "subclass",
        "superorder", "order", "suborder", "infraorder",
        "superfamily", "family", "subfamily",
        "tribe", "subtribe", "genus", "subgenus",
    ]

    def lineage_of(sp: dict[str, Any]) -> list[dict[str, Any]]:
        # Rich lineage preferred; fall back to the flat taxonomy map if data.lineage is missing.
        rich = ((sp.get("data") or {}).get("lineage")) or []
        if rich:
            return rich
        flat = sp.get("taxonomy") or {}
        if not isinstance(flat, dict):
            return []
        return [
            {"rank": rank, "name": flat[rank], "taxid": known.get((flat[rank], rank))}
            for rank in RANK_ORDER
            if rank in flat and flat[rank]
        ]

    # A taxon has exactly one parent. Rows differ in how much of the lineage they carry (older
    # rows skip "clade" levels), so process the most detailed lineages first and let them win;
    # otherwise the same taxon is attached under two parents and its subtree is drawn twice.
    parent_of: dict[int, int] = {}

    def link(parent: int, child: int) -> None:
        if child == parent or child in parent_of:
            return
        up, hops = parent, 0
        while up in parent_of and hops < 80:  # never create a cycle
            up = parent_of[up]
            hops += 1
            if up == child:
                return
        parent_of[child] = parent
        info[parent]["children"].add(child)

    prepared = [(sp, lineage_of(sp)) for sp in species]
    prepared.sort(key=lambda item: -len(item[1]))

    for sp, lineage in prepared:
        sp_taxid = sp.get("ncbi_tax_id")
        sp_name = sp["scientific_name"]
        sp_rank = sp.get("rank") or "species"

        # Walk lineage from root → species. Each item's parent is the previous item.
        parent_key = LUCA
        for entry in lineage:
            key = register(entry.get("taxid"), entry["name"], entry.get("rank"))
            link(parent_key, key)
            parent_key = key

        # Attach the species itself under its last ancestor.
        if sp_taxid:
            link(parent_key, register(sp_taxid, sp_name, sp_rank))

    def build(key: int, visited: set[int]) -> dict[str, Any]:
        if key in visited:
            node = info.get(key, {})
            return {
                "taxid": node.get("taxid"),
                "name": node.get("name", str(key)),
                "rank": node.get("rank"),
                "children": [],
            }
        visited = visited | {key}
        node = info[key]
        children = sorted(node["children"], key=lambda k: info[k]["name"])
        return {
            "taxid": node.get("taxid"),
            "name": node["name"],
            "rank": node.get("rank"),
            "children": [build(c, visited) for c in children if c != key],
        }

    return build(LUCA, set())

@router.post("/tree/invalidate")
async def invalidate_tree() -> dict[str, str]:
    """Called internally after species mutations."""
    await invalidate_tree_cache()
    return {"status": "cleared"}


# ─── Short description of a taxon (info window on the tree) ─────────────

_SUMMARY_TTL = 24 * 3600
_SUMMARY_MAX = 512
_summary_cache: dict[str, tuple[float, dict[str, Any]]] = {}


_THUMB_WIDTH_RE = re.compile(r"/(\d+)px-")


def _sized_thumbnail(url: str | None, width: int = 500) -> str | None:
    """Wikimedia thumbnails encode their width in the URL; ask for one that suits the window."""
    if not url or "/thumb/" not in url:
        return url
    return _THUMB_WIDTH_RE.sub(f"/{width}px-", url, count=1)


def _clean_summary(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Drop empty results and Wikipedia disambiguation pages ("X may refer to ...")."""
    if not raw or not raw.get("extract"):
        return {"extract": None}
    extract = str(raw["extract"]).strip()
    if "may refer to" in extract[:240].lower():
        return {"extract": None}
    return {
        "extract": extract,
        "description": raw.get("description"),
        "url": raw.get("wikipedia_url"),
        "image": _sized_thumbnail(raw.get("thumbnail_url")),
    }


@router.get("/tree/summary")
@limiter.limit("60/minute")
async def taxon_summary(
    request: Request, name: str = Query(..., min_length=2, max_length=120)
) -> dict[str, Any]:
    """Wikipedia lead paragraph for a taxon name. Public; cached for a day per name."""
    key = name.strip().lower()
    hit = _summary_cache.get(key)
    if hit and time.time() - hit[0] < _SUMMARY_TTL:
        return {"name": name, **hit[1]}
    result = _clean_summary(await wikipedia.fetch_summary(name.strip()))
    if len(_summary_cache) >= _SUMMARY_MAX:
        _summary_cache.pop(next(iter(_summary_cache)))
    _summary_cache[key] = (time.time(), result)
    return {"name": name, **result}
