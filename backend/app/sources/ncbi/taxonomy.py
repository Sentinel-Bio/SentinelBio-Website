"""NCBI Taxonomy: name resolution, lineage records, descendant listing."""
from __future__ import annotations

from typing import Any

from Bio import Entrez


def resolve_name_to_taxid(name: str) -> int | None:
    """Given a scientific or common name, find the NCBI TaxID."""
    handle = Entrez.esearch(db="taxonomy", term=name)
    record = Entrez.read(handle)
    handle.close()
    ids = record.get("IdList", [])
    if not ids:
        return None
    return int(ids[0])


def fetch_taxonomy(taxid: int) -> dict[str, Any] | None:
    """Fetch the taxonomy record for a TaxID.

    Returns a dict with:
      - scientific_name: str
      - rank: str
      - common_name: str | None
      - lineage: list of {rank, name, taxid} — ordered root → leaf, self-exclusive
      - other_names: list[str]
    """
    handle = Entrez.efetch(db="taxonomy", id=str(taxid), retmode="xml")
    records = Entrez.read(handle)
    handle.close()
    if not records:
        return None
    return record_to_taxon(records[0], taxid)


def record_to_taxon(rec: Any, taxid: int | None = None) -> dict[str, Any]:
    """Turn one parsed NCBI Taxonomy record (``Entrez.read`` output) into our taxon dict.

    Shared by the single-taxon path above and the bulk fetcher, so both store the same shape.
    """
    if taxid is None:
        taxid = int(rec["TaxId"])

    # LineageEx is the rich form — rank, name, AND TaxID for every ancestor.
    lineage: list[dict[str, Any]] = []
    for lin in rec.get("LineageEx", []):
        rank = (lin.get("Rank") or "").lower()
        name = lin.get("ScientificName")
        lin_taxid = lin.get("TaxId")
        if not name:
            continue
        try:
            lin_taxid_int = int(lin_taxid) if lin_taxid else None
        except (TypeError, ValueError):
            lin_taxid_int = None
        if rank and rank != "no rank":
            lineage.append({
                "rank": rank,
                "name": name,
                "taxid": lin_taxid_int,
            })

    # Convenience map for backwards compat.
    taxonomy_map: dict[str, str] = {e["rank"]: e["name"] for e in lineage}

    self_rank = (rec.get("Rank") or "").lower()
    if self_rank and self_rank != "no rank":
        taxonomy_map[self_rank] = rec.get("ScientificName", "")

    other_names_block = rec.get("OtherNames", {}) or {}
    common_names: list[str] = []
    for key in ("GenbankCommonName", "CommonName"):
        val = other_names_block.get(key)
        if isinstance(val, str):
            common_names.append(val)
        elif isinstance(val, list):
            common_names.extend([str(v) for v in val])

    return {
        "taxid": taxid,
        "scientific_name": rec.get("ScientificName", ""),
        "rank": self_rank,
        "common_name": common_names[0] if common_names else None,
        "common_names": common_names,
        "lineage": lineage,          # rich form with taxids
        "taxonomy_map": taxonomy_map, # flat {rank: name} for existing code
        "division": rec.get("Division"),
        "genetic_code": (rec.get("GeneticCode") or {}).get("GCName"),
    }


def count_nucleotide_records(taxid: int) -> int:
    """How many nucleotide sequences NCBI has for this taxon? Rough indicator of research coverage."""
    handle = Entrez.esearch(db="nucleotide", term=f"txid{taxid}[Organism:exp]", retmax=0)
    record = Entrez.read(handle)
    handle.close()
    return int(record.get("Count", 0))


def count_protein_records(taxid: int) -> int:
    handle = Entrez.esearch(db="protein", term=f"txid{taxid}[Organism:exp]", retmax=0)
    record = Entrez.read(handle)
    handle.close()
    return int(record.get("Count", 0))


def has_genome_assembly(taxid: int) -> bool:
    """Quick check: does NCBI have any assembly for this taxon?"""
    handle = Entrez.esearch(db="assembly", term=f"txid{taxid}[Organism:exp]", retmax=0)
    record = Entrez.read(handle)
    handle.close()
    return int(record.get("Count", 0)) > 0

# ─── Recursive taxonomy + assembly lookup ────────────────────────────


RANK_ORDER = [
    "domain",
    "realm", "subrealm",
    "superkingdom", "kingdom", "subkingdom", "infrakingdom",
    "superphylum", "phylum", "subphylum", "infraphylum", "microphylum",
    "superclass", "class", "subclass", "infraclass", "parvclass",
    "superorder", "order", "suborder", "infraorder", "parvorder",
    "superfamily", "family", "subfamily",
    "supertribe", "tribe", "subtribe",
    "genus", "subgenus",
    "section", "subsection", "series",
    "species group", "species subgroup",
    "species", "subspecies", "forma", "varietas",
]


def list_descendant_taxids(
    root_taxid: int,
    stop_rank: str = "species",
    max_results: int = 10000,
) -> list[int]:
    """Walk the subtree of `root_taxid`, keeping taxa whose rank is at or ABOVE
    `stop_rank` (higher up the tree). The root itself is always included
    regardless of its own rank.

    Example: stop_rank="genus" with root Pinnipedia returns Pinnipedia +
    Otariidae, Phocidae, their subfamilies, and the genera. No species.
    """
    if stop_rank not in RANK_ORDER:
        raise ValueError(f"unknown rank: {stop_rank}")

    stop_index = RANK_ORDER.index(stop_rank)
    acceptable = set(RANK_ORDER[: stop_index + 1])

    handle = Entrez.esearch(
        db="taxonomy",
        term=f"txid{root_taxid}[Subtree]",
        retmax=max_results,
    )
    record = Entrez.read(handle)
    handle.close()
    ids = [int(i) for i in record.get("IdList", [])]
    if not ids:
        return []

    kept: list[int] = []
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        h = Entrez.efetch(db="taxonomy", id=",".join(str(x) for x in chunk), retmode="xml")
        records = Entrez.read(h)
        h.close()
        for rec in records:
            rank = (rec.get("Rank") or "").lower()
            try:
                taxid_val = rec.attributes.get("TaxId") if hasattr(rec, "attributes") else None
                if taxid_val is None:
                    taxid_val = rec.get("TaxId")
                tid = int(taxid_val)
            except (TypeError, ValueError):
                continue

            # Always include the root, regardless of its rank.
            if tid == root_taxid:
                kept.append(tid)
                continue

            if rank in acceptable:
                kept.append(tid)

    return kept


def list_species_members(
    root_taxid: int,
    max_results: int = 500,
) -> list[dict[str, Any]]:
    """List species-rank descendants of `root_taxid` with their scientific names.

    Unlike `list_descendant_taxids` (which returns bare ints and can include
    higher ranks), this returns species-rank taxa only, each as
    {taxid, scientific_name, rank}, ready to drive a per-member gene fetch.

    Used by the family/genus gene pipeline to enumerate "all members of family Y".
    """
    handle = Entrez.esearch(
        db="taxonomy",
        term=f"txid{root_taxid}[Subtree] AND species[Rank]",
        retmax=max_results,
    )
    record = Entrez.read(handle)
    handle.close()
    ids = [int(i) for i in record.get("IdList", [])]
    if not ids:
        return []

    members: list[dict[str, Any]] = []
    for i in range(0, len(ids), 200):
        chunk = ids[i : i + 200]
        h = Entrez.efetch(
            db="taxonomy", id=",".join(str(x) for x in chunk), retmode="xml",
        )
        recs = Entrez.read(h)
        h.close()
        for rec in recs:
            rank = (rec.get("Rank") or "").lower()
            if rank != "species":
                continue
            try:
                tid = int(rec.attributes.get("TaxId")) if hasattr(rec, "attributes") and rec.attributes.get("TaxId") else int(rec.get("TaxId"))
            except (TypeError, ValueError):
                continue
            members.append({
                "taxid": tid,
                "scientific_name": rec.get("ScientificName", ""),
                "rank": rank,
            })
    return members
