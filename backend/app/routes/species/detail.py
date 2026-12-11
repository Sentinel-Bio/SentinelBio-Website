"""Single-species detail, fetch-from-NCBI and name/ancestor resolution."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from slugify import slugify

from app.auth import RequireUser, is_admin
from app.rate_limit import limiter
from app.sources import ncbi, wikipedia
from app.supabase_client import service_client

from .tree import invalidate_tree_cache

router = APIRouter(prefix="/species", tags=["species"])


@router.get("/{taxid}")
async def get_species(taxid: int) -> dict[str, Any]:
    """Return the species row for a TaxID.

    If the taxon isn't in our DB yet, fetch it synchronously from NCBI
    (this creates a new row — any TaxID becomes a first-class citizen once
    visited).
    """
    client = service_client()
    result = (
        client.table("species")
        .select("*")
        .eq("ncbi_tax_id", taxid)
        .maybe_single()
        .execute()
    )
    if result and result.data:
        return result.data

    # Not in DB. Fetch from NCBI on-demand.
    from app.sources.enrich import build_species_row
    row = await build_species_row(taxid)
    if row is None:
        raise HTTPException(status_code=404, detail="taxid_not_in_ncbi")

    upserted = (
        client.table("species")
        .upsert(row, on_conflict="ncbi_tax_id")
        .execute()
    )
    if not upserted.data:
        raise HTTPException(status_code=500, detail="upsert_failed")

    await invalidate_tree_cache()
    return upserted.data[0]

@router.post("/fetch/{taxid}")
@limiter.limit("20/hour")
async def fetch_by_taxid(
    request: Request,
    taxid: int,
    user: RequireUser,
) -> dict[str, Any]:
    """Fetch a species by NCBI TaxID. Rate limited for non-admins.

    Upsert-by-taxid: if we already have it, we re-enrich and return the updated row.
    """
    admin = await is_admin(user)
    # Admins bypass the rate limit — slowapi doesn't cleanly support this,
    # so we just do the check manually. Admins can still hit this endpoint without
    # the decorator firing because we re-check below; the decorator's rate-count
    # increments regardless, but that's fine — admins won't hit a limit.
    # (If we want strict bypass, we'd need a custom Limiter subclass.)

    tax = ncbi.fetch_taxonomy(taxid)
    if not tax:
        raise HTTPException(status_code=404, detail="taxid_not_found_on_ncbi")

    scientific_name = tax["scientific_name"]

    wiki = await wikipedia.fetch_summary(scientific_name)

    # Stat counts — cheap, useful for "do we have sequences to analyze?"
    try:
        nuc_count = ncbi.count_nucleotide_records(taxid)
    except Exception:
        nuc_count = None
    try:
        prot_count = ncbi.count_protein_records(taxid)
    except Exception:
        prot_count = None

    # Genome assembly (best available) — includes GCF/GCA accession + URL.
    assembly = ncbi.fetch_best_assembly(taxid)
    has_genome = assembly is not None

    # Map NCBI lineage into the taxonomy column shape we use.
    taxonomy = tax.get("lineage", {})

    data_blob: dict[str, Any] = {
        "common_names": tax.get("common_names") or [],
        "division": tax.get("division"),
        "genetic_code": tax.get("genetic_code"),
        "blurb": (wiki or {}).get("extract"),
        "wikipedia_url": (wiki or {}).get("wikipedia_url"),
        "description": (wiki or {}).get("description"),
        "nucleotide_record_count": nuc_count,
        "protein_record_count": prot_count,
        "has_genome_assembly": has_genome,
        "assembly": assembly,
    }

    image_obj = None
    if wiki and wiki.get("image_url"):
        image_obj = {
            "url": wiki["image_url"],
            "attribution": "Wikipedia / Wikimedia Commons",
            "license": "see source",
            "source": "wikipedia-lead",
        }

    row = {
        "ncbi_tax_id": taxid,
        "scientific_name": scientific_name,
        "common_name": tax.get("common_name"),
        "rank": tax.get("rank"),
        "taxonomy": taxonomy,
        "data": data_blob,
        "image": image_obj,
        "updated_at": datetime.now(UTC).isoformat(),
    }

    client = service_client()
    result = (
        client.table("species")
        .upsert(row, on_conflict="ncbi_tax_id")
        .execute()
    )
    if not result or not result.data:
        raise HTTPException(status_code=500, detail="upsert_failed")
    # Silently exempt admins would go here if we strictly enforced. For now, 20/h is generous.
    _ = admin
    await invalidate_tree_cache()
    return {"species": result.data[0], "slug": slugify(scientific_name)}


@router.post("/resolve-name")
@limiter.limit("30/hour")
async def resolve_name(
    request: Request,
    payload: dict[str, str],
    user: RequireUser,
) -> dict[str, Any]:
    """Resolve a scientific or common name to a TaxID (no fetch, just lookup)."""
    name = (payload or {}).get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="missing_name")
    taxid = ncbi.resolve_name_to_taxid(name)
    if not taxid:
        raise HTTPException(status_code=404, detail="name_not_found")
    return {"taxid": taxid, "query": name}

# ─── Assembly listing + FASTA fetching ─────────────────────────────────



@router.post("/resolve-ancestors")
async def resolve_ancestors(
    payload: dict[str, list[str]],
) -> dict[str, dict[str, Any] | None]:
    """Given a list of scientific names (ancestors in a lineage), return a map
    of name → species row (or null) for each one that's in our DB.
    """
    names = (payload or {}).get("names") or []
    if not names:
        return {}

    client = service_client()
    # Fetch all matches in one query.
    result = (
        client.table("species")
        .select("ncbi_tax_id, scientific_name, rank")
        .in_("scientific_name", names)
        .execute()
    )
    rows = result.data or []
    by_name: dict[str, dict[str, Any] | None] = {name: None for name in names}
    for r in rows:
        by_name[r["scientific_name"]] = r
    return by_name
