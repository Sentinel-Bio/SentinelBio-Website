"""NCBI Assembly / virus genomes: finding and listing genome assemblies."""
from __future__ import annotations

import re
from typing import Any

from Bio import Entrez

from app.sources.ncbi.taxonomy import fetch_taxonomy


def fetch_best_assembly(taxid: int) -> dict[str, str] | None:
    """Return the 'best' genome assembly accession+links for this TaxID.

    Ranking:
      1. reference genome
      2. representative genome
      3. anything else
    """
    try:
        handle = Entrez.esearch(
            db="assembly",
            term=f"txid{taxid}[Organism:exp]",
            retmax=20,
        )
        record = Entrez.read(handle)
        handle.close()
        ids = record.get("IdList", [])
        if not ids:
            # No Assembly-DB entry. For viruses / organelle-only taxa the genome
            # lives in nuccore; surface the best complete-genome record so the
            # species card reflects that a genome is in fact available.
            viral = list_viral_genomes(taxid, limit=1)
            if viral:
                v = viral[0]
                return {
                    "accession": v["accession"],
                    "name": v["name"],
                    "refseq_category": v.get("category", ""),
                    "ftp": "",
                    "source_db": "nuccore",
                    "url": f"https://www.ncbi.nlm.nih.gov/nuccore/{v['accession']}",
                }
            return None

        handle = Entrez.esummary(db="assembly", id=",".join(ids))
        summary = Entrez.read(handle)
        handle.close()
        assemblies = summary.get("DocumentSummarySet", {}).get("DocumentSummary", [])
        if not assemblies:
            return None

        def score(a):
            cat = (a.get("RefSeq_category") or "").lower()
            if cat == "reference genome":
                return 0
            if cat == "representative genome":
                return 1
            return 2

        best = min(assemblies, key=score)
        accession = best.get("AssemblyAccession", "")
        ftp = best.get("FtpPath_RefSeq") or best.get("FtpPath_GenBank") or ""
        return {
            "accession": accession,
            "name": best.get("AssemblyName", ""),
            "refseq_category": best.get("RefSeq_category", ""),
            "ftp": ftp,
            "url": (
                f"https://www.ncbi.nlm.nih.gov/datasets/genome/{accession}/"
                if accession else ""
            ),
        }
    except Exception:
        return None


def fetch_assembly_count(taxid: int) -> int:
    """Count of genome assemblies associated with this taxon (including descendants).

    Uses Entrez against the 'assembly' db with a taxonomy query.
    """
    from Bio import Entrez

    try:
        handle = Entrez.esearch(
            db="assembly",
            term=f"txid{taxid}[Organism:exp]",
            retmax=0,
        )
        result = Entrez.read(handle)
        handle.close()
        return int(result.get("Count", 0))
    except Exception:
        return 0


def list_assemblies(taxid: int, limit: int = 100) -> list[dict[str, Any]]:
    """List all genome assemblies for a taxon (direct assignment, not descendants).

    Returns assemblies sorted: RefSeq (GCF) first, then GenBank (GCA), by date desc.
    Each entry: {accession, name, category, level, submitter, submission_date,
                 size_mb, ftp_url, type}
    """
    from Bio import Entrez

    try:
        search = Entrez.esearch(
            db="assembly",
            term=f"txid{taxid}[Organism:noexp]",
            retmax=limit,
        )
        search_result = Entrez.read(search)
        search.close()

        ids = search_result.get("IdList", [])
        if not ids:
            # No genome assembly. This is the normal case for viruses and many
            # organelle-only taxa, whose genomes live in nuccore rather than the
            # Assembly DB. Fall back to a nuccore "complete genome" search so the
            # picker isn't empty for e.g. Mayaro virus.
            return list_viral_genomes(taxid, limit=limit)

        summary = Entrez.esummary(db="assembly", id=",".join(ids))
        summary_result = Entrez.read(summary)
        summary.close()

        docs = summary_result.get("DocumentSummarySet", {}).get("DocumentSummary", [])

        assemblies = []
        for doc in docs:
            accession = doc.get("AssemblyAccession", "")
            if not accession:
                continue

            ftp_path = doc.get("FtpPath_RefSeq") or doc.get("FtpPath_GenBank") or ""
            meta = doc.get("Meta", "")

            # Extract genome size if present in Meta XML-like field.
            size_mb = None
            if "total_length" in meta:
                match = re.search(r'<Stat[^>]*category="total_length"[^>]*>(\d+)</Stat>', meta)
                if match:
                    size_mb = round(int(match.group(1)) / 1_000_000, 1)

            assemblies.append({
                "accession": accession,
                "name": doc.get("AssemblyName", ""),
                "category": doc.get("RefSeq_category", ""),  # representative / reference / na
                "level": doc.get("AssemblyStatus", ""),      # complete / chromosome / scaffold / contig
                "submitter": doc.get("SubmitterOrganization", ""),
                "submission_date": doc.get("AsmReleaseDate_GenBank", "") or doc.get("SubmissionDate", ""),
                "size_mb": size_mb,
                "ftp_url": ftp_path,
                "type": "GCF" if accession.startswith("GCF_") else "GCA" if accession.startswith("GCA_") else "other",
            })

        # Sort: GCF first, then by date desc.
        def sort_key(a: dict[str, Any]) -> tuple:
            type_priority = 0 if a["type"] == "GCF" else 1 if a["type"] == "GCA" else 2
            date = a.get("submission_date", "")
            return (type_priority, -len(date), date)  # desc date via length+lexical

        assemblies.sort(key=sort_key, reverse=True)
        assemblies.sort(key=lambda a: 0 if a["type"] == "GCF" else 1 if a["type"] == "GCA" else 2)
        return assemblies
    except Exception as e:
        print(f"[ncbi] list_assemblies failed for {taxid}: {e}")
        return []


def _division_for_taxid(taxid: int) -> str | None:
    """Return the NCBI taxonomy Division (e.g. 'Viruses', 'Mammals', 'Bacteria')
    for a taxon. Used to decide whether to look in the Assembly DB (eukaryotes /
    prokaryotes) or nuccore (viruses, organelles)."""
    try:
        tax = fetch_taxonomy(taxid)
        return (tax or {}).get("division")
    except Exception:
        return None


def list_viral_genomes(taxid: int, limit: int = 100) -> list[dict[str, Any]]:
    """List 'complete genome' nucleotide records for a taxon from nuccore.

    NCBI's Assembly database barely covers viruses — most viral genomes live in
    nuccore as RefSeq (NC_*) or GenBank records, not as GCF/GCA assemblies. This
    is why an Assembly-only search returns nothing for e.g. Mayaro virus while it
    happily returns assemblies for eukaryotes. We search nuccore directly and
    shape the results to look like the assembly rows the frontend expects, so the
    AssemblyPicker can render them with no changes.

    RefSeq (NC_) records are surfaced first, mirroring the GCF-first ordering.
    """
    from Bio import Entrez

    try:
        # "complete genome" catches the canonical full-length records; the
        # txid[Organism:exp] scopes to the taxon and its descendants (e.g. a
        # virus species with several segments / strains).
        search = Entrez.esearch(
            db="nuccore",
            term=(
                f"txid{taxid}[Organism:exp] "
                f"AND (complete genome[Title] OR complete sequence[Title]) "
                f"AND (refseq[Filter] OR genbank[Filter])"
            ),
            retmax=limit,
            sort="SLEN",  # longest first ~ most complete
        )
        result = Entrez.read(search)
        search.close()
        ids = result.get("IdList", [])
        if not ids:
            return []

        summary = Entrez.esummary(db="nuccore", id=",".join(ids))
        docs = Entrez.read(summary)
        summary.close()

        genomes: list[dict[str, Any]] = []
        for doc in docs:
            acc = str(doc.get("AccessionVersion") or doc.get("Caption") or "")
            if not acc:
                continue
            length = int(doc.get("Length", 0) or 0)
            title = str(doc.get("Title", ""))
            is_refseq = acc.startswith(("NC_", "NG_", "AC_"))
            create_date = str(doc.get("CreateDate", "") or "")
            genomes.append({
                "accession": acc,
                "name": title[:120],
                "category": "reference genome" if is_refseq else "",
                "level": "complete genome",
                "submitter": "",
                "submission_date": create_date,
                "size_mb": round(length / 1_000_000, 4) if length else None,
                "ftp_url": "",  # nuccore records are fetched via efetch, not FTP
                # 'type' drives the picker's filter pills + ordering. We use a
                # distinct 'NUC' type so the frontend can tell these apart from
                # GCF/GCA assemblies and route the fetch through the right path.
                "type": "NUC",
                "source_db": "nuccore",
                "is_refseq": is_refseq,
            })

        # RefSeq (NC_) first, then by length desc (already sorted by SLEN but the
        # secondary date/refseq sort makes intent explicit).
        genomes.sort(key=lambda g: (0 if g["is_refseq"] else 1, -(g["size_mb"] or 0)))
        return genomes
    except Exception as e:
        print(f"[ncbi] list_viral_genomes failed for {taxid}: {e}")
        return []


def fetch_assembly_fasta_url(accession: str) -> str | None:
    """Given an assembly accession (GCF_000001.1 style), return the FTP URL to
    the genomic FASTA file. NCBI stores these as {accession}_{name}_genomic.fna.gz.
    """
    from Bio import Entrez

    try:
        search = Entrez.esearch(db="assembly", term=accession, retmax=1)
        result = Entrez.read(search)
        search.close()
        ids = result.get("IdList", [])
        if not ids:
            return None

        summary = Entrez.esummary(db="assembly", id=ids[0])
        s = Entrez.read(summary)
        summary.close()

        docs = s.get("DocumentSummarySet", {}).get("DocumentSummary", [])
        if not docs:
            return None

        ftp = docs[0].get("FtpPath_RefSeq") or docs[0].get("FtpPath_GenBank")
        if not ftp:
            return None

        name = docs[0].get("AssemblyName", "")
        acc = docs[0].get("AssemblyAccession", accession)
        # FTP convention: {ftp}/{acc}_{name}_genomic.fna.gz
        # But the filename uses underscore-joined accession + name.
        basename = f"{acc}_{name}".replace(" ", "_")
        # Convert FTP URL to HTTPS for browser-friendly fetching.
        https_ftp = ftp.replace("ftp://", "https://")
        return f"{https_ftp}/{basename}_genomic.fna.gz"
    except Exception as e:
        print(f"[ncbi] fetch_assembly_fasta_url failed for {accession}: {e}")
        return None
