"""NCBI-backed per-species data: assemblies, FASTA/GenBank fetching, descendants."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.auth import RequireUser
from app.rate_limit import limiter
from app.sources import ncbi
from app.supabase_client import service_client

router = APIRouter(prefix="/species", tags=["species"])


@router.get("/{taxid}/assemblies")
async def list_species_assemblies(
    taxid: int,
    limit: int = Query(default=100, le=500),
) -> list[dict[str, Any]]:
    """List all NCBI assemblies for a taxon. Read-through to NCBI; not cached."""
    assemblies = ncbi.list_assemblies(taxid, limit=limit)
    return assemblies


@router.get("/{taxid}/fetch-assembly-fasta")
@limiter.limit("20/hour")
async def fetch_assembly_fasta(
    request: Request,
    taxid: int,
    user: RequireUser,
    accession: str = Query(..., description="Assembly accession (GCF_xxx or GCA_xxx)"),
) -> dict[str, Any]:
    """Return the HTTPS URL for a genome assembly FASTA (gzipped).

    The frontend downloads directly from NCBI. We don't proxy the bytes through
    our backend — genomes are 50 MB to 5 GB and we don't want to double the
    bandwidth cost.
    """
    url = ncbi.fetch_assembly_fasta_url(accession)
    if not url:
        raise HTTPException(status_code=404, detail="assembly_not_found")
    return {"url": url, "accession": accession}


@router.post("/{taxid}/fetch-gene-fasta")
@limiter.limit("30/hour")
async def fetch_gene_fasta_endpoint(
    request: Request,
    taxid: int,
    user: RequireUser,
    payload: dict[str, str],
) -> dict[str, str]:
    """Fetch a gene's FASTA sequence for this species. Returns the raw FASTA text."""
    gene_symbol = (payload or {}).get("gene_symbol", "").strip()
    if not gene_symbol:
        raise HTTPException(status_code=400, detail="missing_gene_symbol")

    fasta = await asyncio.to_thread(ncbi.fetch_gene_fasta, taxid, gene_symbol)
    if not fasta:
        raise HTTPException(status_code=404, detail="gene_not_found_for_species")

    return {"fasta": fasta, "gene_symbol": gene_symbol, "taxid": str(taxid)}

@router.get("/{taxid}/descendants")
async def get_descendants_sample(
    taxid: int,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Return a sample of species/subtaxa that are descendants of `taxid` in
    the *current* DB. Used by the group pages to show representative examples.

    We match on any taxonomy field equal to the root's scientific name.
    """
    client = service_client()
    # Fetch the root to know its scientific name.
    root = (
        client.table("species")
        .select("scientific_name, rank")
        .eq("ncbi_tax_id", taxid)
        .maybe_single()
        .execute()
    )
    if not root or not root.data:
        return []
    root_name = root.data["scientific_name"]

    # Query species whose taxonomy contains the root name in any position.
    # Postgres operator @> would require the rank, so we go wider and filter
    # client-side using a select * and in-process scan. For real volume this
    # needs an index or RPC, but at <10k species it's fine.
    all_rows = (
        client.table("species")
        .select("*")
        .order("updated_at", desc=True)
        .limit(2000)
        .execute()
    )
    candidates = []
    for row in all_rows.data or []:
        tax = row.get("taxonomy") or {}
        if row.get("scientific_name") == root_name:
            continue
        # Only species-rank entries in the gallery.
        if (row.get("rank") or "").lower() != "species":
            continue
        # `taxonomy` is normally {rank: name}, but some rows hold the lineage as a list of
        # {name, rank, taxid} entries; accept both.
        names = (
            tax.values()
            if isinstance(tax, dict)
            else (t.get("name") if isinstance(t, dict) else t for t in tax)
        )
        if any(v == root_name for v in names):
            candidates.append(row)
    # Seeded-by-day pseudo-random selection — stable within a day, shuffles tomorrow.
    import random
    from datetime import date
    seed = f"{taxid}:{date.today().isoformat()}"
    rng = random.Random(seed)
    rng.shuffle(candidates)
    return candidates[:limit]

# ─── GenBank records ───────────────────────────────────────────────────

@router.post("/{taxid}/fetch-gene-genbank")
@limiter.limit("30/hour")
async def fetch_gene_genbank_endpoint(
    request: Request,
    taxid: int,
    user: RequireUser,
    payload: dict[str, str],
) -> dict[str, Any]:
    """Fetch a GenBank-format record for a gene (includes annotations)."""
    gene_symbol = (payload or {}).get("gene_symbol", "").strip()
    if not gene_symbol:
        raise HTTPException(status_code=400, detail="missing_gene_symbol")
    gb = await asyncio.to_thread(ncbi.fetch_gene_genbank, taxid, gene_symbol)
    if not gb:
        raise HTTPException(status_code=404, detail="gene_not_found")
    return {"genbank": gb, "gene_symbol": gene_symbol, "taxid": str(taxid)}


@router.post("/fetch-genbank-accession")
@limiter.limit("30/hour")
async def fetch_genbank_by_accession(
    request: Request,
    user: RequireUser,
    payload: dict[str, str],
) -> dict[str, Any]:
    """Fetch GenBank by nucleotide accession."""
    accession = (payload or {}).get("accession", "").strip()
    if not accession:
        raise HTTPException(status_code=400, detail="missing_accession")
    gb = await asyncio.to_thread(ncbi.fetch_genbank_record, accession)
    if not gb:
        raise HTTPException(status_code=404, detail="record_not_found")
    return {"genbank": gb, "accession": accession}


# ─── RCSB structures ───────────────────────────────────────────────────
