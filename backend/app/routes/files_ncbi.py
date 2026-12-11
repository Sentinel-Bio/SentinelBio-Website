"""Project file endpoints that pull data from NCBI (assemblies, gene records)."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.access import project_for
from app.auth import RequireUser
from app.files.records import save_project_file
from app.sources.genbank import extract_first_cds
from app.supabase_client import service_client

router = APIRouter(prefix="/projects", tags=["files"])


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _save_file(
    client, project_id: str, owner_id: str, species_id: str | None,
    *, filename: str, content: bytes, mime_hint: str, source: str,
    source_metadata: dict,
) -> dict:
    """Write an NCBI-sourced file to disk + register it; 500 if the DB insert fails."""
    row = save_project_file(
        client, project_id=project_id, owner_id=owner_id, subdir="ncbi",
        filename=filename, content=content, mime_hint=mime_hint, source=source,
        source_metadata=source_metadata, species_id=species_id,
    )
    if row is None:
        raise HTTPException(status_code=500, detail="file_insert_failed")
    return row


# ─── Server-side NCBI assembly fetch (async via tool_runs) ────────

class NcbiFetchRequest(BaseModel):
    accession: str
    taxid: int
    species_id: str | None = None


@router.post("/{slug}/files/fetch-ncbi-assembly")
async def fetch_ncbi_assembly(
    slug: str,
    payload: NcbiFetchRequest,
    user: RequireUser,
) -> dict[str, Any]:
    """Enqueue an async download of an assembly from NCBI.

    Returns a tool_runs row (status='queued'). The frontend polls runs to
    see when it completes. Multiple downloads can run concurrently in the
    tool worker.

    Previously this was synchronous and blocked one uvicorn worker for
    minutes; now it returns immediately."""
    client = service_client()
    project = project_for(slug, user, "edit")
    # Dedupe: if we already have this accession in project, return the existing file.
    existing = (
        client.table("project_files")
        .select("*")
        .eq("project_id", project["id"])
        .eq("source", "ncbi")
        .execute()
    )
    for f in (existing.data or []):
        meta = f.get("source_metadata") or {}
        if meta.get("accession") == payload.accession and meta.get("kind") != "genomic_region":
            return {
                "status": "exists",
                "file": f,
                "accession": payload.accession,
                "message": f"Assembly {payload.accession} already in project — skipping download.",
            }

    row = {
        "project_id": project["id"],
        "owner_id": user.id,
        "tool": "ncbi_fetch_assembly",
        "label": f"Fetch {payload.accession}",
        "status": "queued",
        "progress": 0,
        "inputs": {
            "species_id": payload.species_id,
            "owner_id": user.id,
        },
        "params": {
            "accession": payload.accession,
            "taxid": payload.taxid,
            "species_id": payload.species_id,
            "owner_id": user.id,
        },
        "created_at": _now(),
        "updated_at": _now(),
    }
    result = client.table("tool_runs").insert(row).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="enqueue_failed")
    return {
        "status": "queued",
        "run_id": result.data[0]["id"],
        "tool": "ncbi_fetch_assembly",
        "accession": payload.accession,
    }


# ─── Gene fetch from NCBI ───────────────────────────────────────────

class GeneFetchRequest(BaseModel):
    gene_symbol: str
    taxid: int
    species_id: str | None = None
    # All outputs are optional — user picks what they want, at least one:
    save_mrna: bool = False
    save_genomic_region: bool = False
    genomic_flank_bp: int = 2000
    extract_cds: bool = False
    save_protein: bool = False
    save_genbank: bool = False


def _existing_ncbi_file(
    client, project_id: str, gene: str, taxid: int, kind: str,
) -> dict | None:
    """Return existing project_file with matching gene/taxid/kind, or None.
    Used to dedupe NCBI fetches — saves bandwidth + NCBI API calls."""
    res = (
        client.table("project_files")
        .select("*")
        .eq("project_id", project_id)
        .eq("source", "ncbi")
        .execute()
    )
    for f in (res.data or []):
        meta = f.get("source_metadata") or {}
        if (
            meta.get("gene") == gene
            and meta.get("taxid") == taxid
            and meta.get("kind") == kind
        ):
            return f
    return None


@router.post("/{slug}/files/fetch-ncbi-gene")
async def fetch_ncbi_gene(
    slug: str,
    payload: GeneFetchRequest,
    user: RequireUser,
) -> dict[str, Any]:
    """Fetch gene artifacts from NCBI. All outputs are optional — user picks.
    At least one must be selected."""
    from app.sources.ncbi import (
        _find_best_mrna_accession,
        fetch_gene_fasta,
        fetch_gene_genbank,
        fetch_gene_genomic_region,
    )

    if not any([
        payload.save_mrna, payload.save_genomic_region,
        payload.extract_cds, payload.save_protein, payload.save_genbank,
    ]):
        raise HTTPException(
            status_code=400,
            detail="select at least one output type",
        )

    client = service_client()
    project = project_for(slug, user, "edit")
    proj_id = project["id"]
    sym = payload.gene_symbol
    tx = payload.taxid
    saved_files: list[dict] = []
    warnings: list[str] = []

    # ── Genomic DNA region ──────────────────────────────────────────
    if payload.save_genomic_region:
        existing = _existing_ncbi_file(client, proj_id, sym, tx, "genomic_region")
        if existing:
            saved_files.append(existing)
            warnings.append(
                f"Genomic region for {sym} already in project — using existing file."
            )
        else:
            region = fetch_gene_genomic_region(tx, sym, flank_bp=payload.genomic_flank_bp)
            if not region:
                warnings.append(
                    f"Genomic region for {sym} (taxid {tx}) not found — "
                    "NCBI may lack a chromosomal assembly for this species."
                )
            else:
                saved_files.append(_save_file(
                    client, proj_id, user.id, payload.species_id,
                    filename=f"{sym}_{tx}.genomic.fasta",
                    content=region["fasta"].encode("utf-8"),
                    mime_hint="fasta",
                    source="ncbi",
                    source_metadata={
                        "gene": sym, "taxid": tx, "kind": "genomic_region",
                        "category": "gene_fasta",
                        "accession": region["accession"],
                        "gene_start": region["gene_start"],
                        "gene_stop": region["gene_stop"],
                        "flank_bp": region["flank_bp"],
                        "strand": region["strand"],
                    },
                ))

    # ── mRNA, CDS, protein, GenBank ────────────────────────────────
    need_mrna_record = any([
        payload.save_mrna, payload.extract_cds,
        payload.save_protein, payload.save_genbank,
    ])

    # If anything needs the mRNA record, resolve which accession we'll use upfront
    # so we can tell the user what was selected.
    selected_accession: str | None = None
    selected_title: str | None = None
    if need_mrna_record:
        hit = _find_best_mrna_accession(tx, sym)
        if hit:
            selected_accession, selected_title = hit
        else:
            warnings.append(
                f"No mRNA record found for {sym} (taxid {tx}) — "
                "mRNA / CDS / protein / GenBank outputs skipped."
            )
            need_mrna_record = False

    if need_mrna_record and selected_accession:
        mrna_text: str | None = None
        genbank_text: str | None = None
        parsed: dict[str, Any] | None = None

        mrna_text = fetch_gene_fasta(tx, sym)
        if not mrna_text:
            warnings.append(
                f"mRNA record for {sym} (taxid {tx}) not found — "
                "mRNA / CDS / protein / GenBank outputs skipped."
            )
        else:
            need_annotation = payload.extract_cds or payload.save_protein or payload.save_genbank
            if need_annotation:
                genbank_text = fetch_gene_genbank(tx, sym)
                if not genbank_text:
                    warnings.append("GenBank record unavailable — CDS/protein outputs skipped.")
                else:
                    try:
                        parsed = extract_first_cds(genbank_text)
                    except ValueError as e:
                        warnings.append(f"GenBank parse failed: {e}")
                    if parsed is None:
                        warnings.append(
                            "No CDS feature found (may be non-coding) — CDS/protein skipped."
                        )

            if payload.save_mrna:
                ex = _existing_ncbi_file(client, proj_id, sym, tx, "mrna")
                if ex:
                    saved_files.append(ex)
                    warnings.append(f"mRNA for {sym} already in project — using existing file.")
                else:
                    saved_files.append(_save_file(
                        client, proj_id, user.id, payload.species_id,
                        filename=f"{sym}_{tx}.mrna.fasta",
                        content=mrna_text.encode("utf-8"),
                        mime_hint="fasta",
                        source="ncbi",
                        source_metadata={
                            "gene": sym, "taxid": tx,
                            "kind": "mrna", "category": "gene_fasta",
                        },
                    ))

            if payload.save_genbank and genbank_text:
                ex = _existing_ncbi_file(client, proj_id, sym, tx, "genbank")
                if ex:
                    saved_files.append(ex)
                    warnings.append(f"GenBank for {sym} already in project — using existing file.")
                else:
                    saved_files.append(_save_file(
                        client, proj_id, user.id, payload.species_id,
                        filename=f"{sym}_{tx}.gb",
                        content=genbank_text.encode("utf-8"),
                        mime_hint="genbank",
                        source="ncbi",
                        source_metadata={
                            "gene": sym, "taxid": tx,
                            "kind": "genbank", "category": "annotation",
                        },
                    ))

            if payload.extract_cds and parsed:
                ex = _existing_ncbi_file(client, proj_id, sym, tx, "cds")
                if ex:
                    saved_files.append(ex)
                    warnings.append(f"CDS for {sym} already in project — using existing file.")
                else:
                    cds_header = (
                        f">{sym}_{tx}_CDS "
                        f"accession={parsed['accession']} "
                        f"coords={parsed['cds_coords']} "
                        f"length={len(parsed['cds_seq'])}bp\n"
                    )
                    cds_body = "\n".join(
                        parsed["cds_seq"][i:i + 60]
                        for i in range(0, len(parsed["cds_seq"]), 60)
                    )
                    saved_files.append(_save_file(
                        client, proj_id, user.id, payload.species_id,
                        filename=f"{sym}_{tx}.cds.fasta",
                        content=(cds_header + cds_body + "\n").encode("utf-8"),
                        mime_hint="fasta",
                        source="ncbi",
                        source_metadata={
                            "gene": sym, "taxid": tx,
                            "kind": "cds", "category": "cds_fasta",
                            "accession": parsed["accession"],
                            "cds_coords": parsed["cds_coords"],
                        },
                    ))

            if payload.save_protein and parsed:
                ex = _existing_ncbi_file(client, proj_id, sym, tx, "protein")
                if ex:
                    saved_files.append(ex)
                    warnings.append(f"Protein for {sym} already in project — using existing file.")
                else:
                    prot_header = (
                        f">{sym}_{tx}_protein "
                        f"accession={parsed['accession']} "
                        f"length={len(parsed['protein_seq'])}aa "
                        f"product=\"{parsed.get('product') or ''}\"\n"
                    )
                    prot_body = "\n".join(
                        parsed["protein_seq"][i:i + 60]
                        for i in range(0, len(parsed["protein_seq"]), 60)
                    )
                    saved_files.append(_save_file(
                        client, proj_id, user.id, payload.species_id,
                        filename=f"{sym}_{tx}.protein.fasta",
                        content=(prot_header + prot_body + "\n").encode("utf-8"),
                        mime_hint="fasta",
                        source="ncbi",
                        source_metadata={
                            "gene": sym, "taxid": tx,
                            "kind": "protein", "category": "protein_fasta",
                            "accession": parsed["accession"],
                        },
                    ))

    return {
        "saved_files": saved_files,
        "warnings": warnings,
        "gene": sym,
        "taxid": tx,
        "n_saved": len(saved_files),
        "selected_accession": selected_accession,
        "selected_title": selected_title,
    }
