"""NCBI nucleotide/gene records: mRNA, GenBank, genomic regions, FASTA."""
from __future__ import annotations

import re

from Bio import Entrez


def fetch_nuccore_fasta(accession: str) -> str | None:
    """Fetch a full nucleotide record as FASTA text (for viral/organelle genomes
    that have no Assembly FTP path). Returns FASTA text or None."""

    try:
        handle = Entrez.efetch(
            db="nuccore", id=accession, rettype="fasta", retmode="text",
        )
        fasta = handle.read()
        handle.close()
        return fasta if fasta.strip() else None
    except Exception as e:
        print(f"[ncbi] fetch_nuccore_fasta failed for {accession}: {e}")
        return None


def _find_best_mrna_accession(
    taxid: int,
    gene_symbol: str,
) -> tuple[str, str] | None:
    """Find the best RefSeq mRNA accession for a gene.

    Returns (accession, description) or None.

    Strategy:
    1. Search nuccore directly for mRNA records matching gene + taxid.
    2. Prefer NM_ (curated RefSeq) over XM_ (predicted) over anything else.
    3. Among multiple NM_/XM_ hits, prefer the longest (most complete).
    4. Never return genomic DNA accessions (NC_, NW_, NT_, NZ_).
    """

    # Direct mRNA search — avoids the elink fallback that returns genomic records.
    search = Entrez.esearch(
        db="nuccore",
        term=(
            f"{gene_symbol}[Gene Name] "
            f"AND txid{taxid}[Organism:noexp] "
            f"AND mRNA[Filter] "
            f"AND RefSeq[Filter]"
        ),
        retmax=20,
        usehistory="y",
    )
    result = Entrez.read(search)
    search.close()
    ids = result.get("IdList", [])

    if not ids:
        # Widen: try without RefSeq filter (catches some species with no curated mRNAs)
        search2 = Entrez.esearch(
            db="nuccore",
            term=(
                f"{gene_symbol}[Gene Name] "
                f"AND txid{taxid}[Organism:noexp] "
                f"AND mRNA[Filter]"
            ),
            retmax=20,
        )
        result2 = Entrez.read(search2)
        search2.close()
        ids = result2.get("IdList", [])

    if not ids:
        return None

    # Fetch summaries to get accession + sequence length + title.
    summary_handle = Entrez.esummary(db="nuccore", id=",".join(ids))
    summaries = Entrez.read(summary_handle)
    summary_handle.close()

    # Score each candidate: NM_ = 2, XM_ = 1, anything else = 0
    # Tiebreak: longer sequence wins (more complete transcript).
    def _score(s: dict) -> tuple[int, int]:
        acc = str(s.get("Caption", "") or s.get("AccessionVersion", ""))
        if acc.startswith("NM_"):
            return (2, int(s.get("Length", 0)))
        if acc.startswith("XM_"):
            return (1, int(s.get("Length", 0)))
        # Reject genomic accessions outright.
        for bad_prefix in ("NC_", "NW_", "NT_", "NZ_", "NG_"):
            if acc.startswith(bad_prefix):
                return (-1, 0)
        return (0, int(s.get("Length", 0)))

    valid = [s for s in summaries if _score(s)[0] >= 0]
    if not valid:
        return None

    best = max(valid, key=_score)
    acc = str(best.get("AccessionVersion") or best.get("Caption") or "")
    title = str(best.get("Title", ""))
    return acc, title


def fetch_genbank_record(accession: str) -> str | None:
    """Fetch a GenBank-format record by accession. Returns raw .gb text."""
    try:
        handle = Entrez.efetch(
            db="nuccore", id=accession, rettype="gbwithparts", retmode="text",
        )
        text = handle.read()
        handle.close()
        return text if text.strip() else None
    except Exception as e:
        print(f"[ncbi] fetch_genbank_record failed for {accession}: {e}")
        return None


def fetch_gene_fasta(taxid: int, gene_symbol: str) -> str | None:
    """Fetch the best RefSeq mRNA FASTA for a gene. Returns FASTA text or None."""

    try:
        hit = _find_best_mrna_accession(taxid, gene_symbol)
        if not hit:
            return None
        accession, title = hit
        print(f"[ncbi] fetch_gene_fasta: using {accession} ({title[:80]})")

        handle = Entrez.efetch(
            db="nuccore", id=accession, rettype="fasta", retmode="text",
        )
        fasta = handle.read()
        handle.close()
        return fasta if fasta.strip() else None
    except Exception as e:
        print(f"[ncbi] fetch_gene_fasta failed for {gene_symbol}/{taxid}: {e}")
        return None


def fetch_gene_fasta_by_id(gene_id: str) -> str | None:
    """Fetch a representative sequence FASTA for an NCBI Gene ID.

    A Gene ID (e.g. "7157" for human TP53) isn't itself a sequence — it links to
    several. We prefer the RefSeq RNA (elink gene→nuccore_refseqrna); if there's
    none (common for viral/prokaryote genes), fall back to the RefSeq protein
    (gene→protein_refseq), then to any linked nuccore record. Returns FASTA text
    or None.
    """

    gid = str(gene_id).strip()
    if not gid.isdigit():
        # Allow passing a "GeneID:NNNN" or symbol-like value gracefully.
        m = re.search(r"(\d+)", gid)
        if not m:
            print(f"[ncbi] fetch_gene_fasta_by_id: '{gene_id}' is not a numeric Gene ID")
            return None
        gid = m.group(1)

    link_targets = [
        ("nuccore", "gene_nuccore_refseqrna", "fasta"),
        ("protein", "gene_protein_refseq", "fasta"),
        ("nuccore", "gene_nuccore_refseqgene", "fasta"),
        ("nuccore", "gene_nuccore", "fasta"),
    ]
    try:
        for db, linkname, rettype in link_targets:
            try:
                handle = Entrez.elink(dbfrom="gene", db=db, id=gid, linkname=linkname)
                rec = Entrez.read(handle)
                handle.close()
            except Exception:
                continue
            ids: list[str] = []
            for ls in rec:
                for lsdb in ls.get("LinkSetDb", []):
                    for link in lsdb.get("Link", []):
                        if link.get("Id"):
                            ids.append(link["Id"])
            if not ids:
                continue
            acc = ids[0]
            print(f"[ncbi] fetch_gene_fasta_by_id: gene {gid} → {db} {acc} via {linkname}")
            h = Entrez.efetch(db=db, id=acc, rettype=rettype, retmode="text")
            fasta = h.read()
            h.close()
            if fasta and fasta.strip():
                return fasta
        print(f"[ncbi] fetch_gene_fasta_by_id: no linked sequence for gene {gid}")
        return None
    except Exception as e:
        print(f"[ncbi] fetch_gene_fasta_by_id failed for {gene_id}: {e}")
        return None


def fetch_gene_genbank(taxid: int, gene_symbol: str) -> str | None:
    """Fetch the best RefSeq mRNA record as annotated GenBank text."""

    try:
        hit = _find_best_mrna_accession(taxid, gene_symbol)
        if not hit:
            return None
        accession, title = hit
        print(f"[ncbi] fetch_gene_genbank: using {accession} ({title[:80]})")

        handle = Entrez.efetch(
            db="nuccore", id=accession, rettype="gbwithparts", retmode="text",
        )
        gb = handle.read()
        handle.close()
        return gb if gb.strip() else None
    except Exception as e:
        print(f"[ncbi] fetch_gene_genbank failed for {gene_symbol}/{taxid}: {e}")
        return None


def fetch_gene_genomic_region(
    taxid: int,
    gene_symbol: str,
    flank_bp: int = 2000,
) -> dict | None:
    """Fetch the chromosomal DNA region containing a gene.

    Returns {fasta, accession, gene_start, gene_stop, fetch_start, fetch_stop,
    strand, gene_id, flank_bp} or None.

    Walks Entrez Gene XML to find <Entrezgene_locus> → <Gene-commentary_seqs>
    → <Seq-loc_int> → <Seq-interval>, which is the canonical gene-level
    chromosomal location (not exon-level).
    """

    try:
        # Step 1: find the gene ID.
        search = Entrez.esearch(
            db="gene",
            term=f"{gene_symbol}[Gene Name] AND txid{taxid}[Organism:noexp]",
            retmax=5,
        )
        result = Entrez.read(search)
        search.close()
        gene_ids = result.get("IdList", [])
        if not gene_ids:
            print(f"[ncbi] no gene found for {gene_symbol}/{taxid}")
            return None
        gene_id = gene_ids[0]

        # Step 2: fetch Gene XML and parse into Python dict.
        fetch_xml = Entrez.efetch(db="gene", id=gene_id, retmode="xml")
        parsed = Entrez.read(fetch_xml)
        fetch_xml.close()

        if not parsed:
            print(f"[ncbi] gene {gene_id} returned empty XML")
            return None

        # Biopython parses NCBI Gene XML into a list of Entrezgene dicts.
        entrezgene = parsed[0] if isinstance(parsed, list) else parsed
        locus_list = entrezgene.get("Entrezgene_locus", [])
        if not locus_list:
            print(f"[ncbi] gene {gene_id} has no Entrezgene_locus")
            return None

        # Pick the locus marked as "primary" if there is one (RefSeq assembly).
        # Otherwise take the first non-empty entry.
        primary_locus = None
        for loc in locus_list:
            # The primary locus has a Gene-commentary_heading like "Reference GRCh38..."
            # but more reliably, it has Gene-commentary_seqs populated.
            seqs = loc.get("Gene-commentary_seqs", [])
            if seqs:
                primary_locus = loc
                break
        if primary_locus is None:
            print(f"[ncbi] gene {gene_id} has no Gene-commentary_seqs in any locus")
            return None

        # Walk into the Seq-loc → Seq-interval structure.
        # Path: Gene-commentary_seqs[0] → Seq-loc_int → Seq-interval
        seq_loc = primary_locus["Gene-commentary_seqs"][0]
        # seq_loc is a Seq-loc dict; we want Seq-loc_int (interval) or Seq-loc_mix
        # for compound locations.
        seq_int = None
        if "Seq-loc_int" in seq_loc:
            seq_int_wrap = seq_loc["Seq-loc_int"]
            seq_int = seq_int_wrap.get("Seq-interval")
        elif "Seq-loc_mix" in seq_loc:
            # Compound location — take the union start/end
            mix = seq_loc["Seq-loc_mix"]
            sublocs = mix if isinstance(mix, list) else []
            starts, stops = [], []
            chr_id_dict = None
            for sub in sublocs:
                if "Seq-loc_int" in sub:
                    si = sub["Seq-loc_int"].get("Seq-interval")
                    if si:
                        starts.append(int(si["Seq-interval_from"]))
                        stops.append(int(si["Seq-interval_to"]))
                        if chr_id_dict is None:
                            chr_id_dict = si.get("Seq-interval_id")
            if starts and stops and chr_id_dict:
                # Synthesize a flat Seq-interval-like dict
                seq_int = {
                    "Seq-interval_from": min(starts),
                    "Seq-interval_to": max(stops),
                    "Seq-interval_id": chr_id_dict,
                    "Seq-interval_strand": sublocs[0].get("Seq-loc_int", {}).get("Seq-interval", {}).get("Seq-interval_strand"),
                }

        if seq_int is None:
            print(f"[ncbi] gene {gene_id} has no Seq-interval (locus structure unrecognized)")
            return None

        # Pull coordinates (0-based in XML).
        gene_start = int(seq_int["Seq-interval_from"]) + 1
        gene_stop = int(seq_int["Seq-interval_to"]) + 1

        # Strand
        strand_block = seq_int.get("Seq-interval_strand", {})
        # In Biopython's parse, this is {"Na-strand": {"attributes": {"value": "minus"}}}
        # or just a string under different versions.
        strand_val = "+"
        try:
            if isinstance(strand_block, dict):
                na = strand_block.get("Na-strand")
                if isinstance(na, dict):
                    if na.get("attributes", {}).get("value") == "minus":
                        strand_val = "-"
                elif na == "minus":
                    strand_val = "-"
        except Exception:
            pass

        # Chromosome / contig accession.
        # Seq-interval_id → Seq-id → Seq-id_gi (a number, e.g. "568815596")
        # OR Seq-id_other → Textseq-id → Textseq-id_accession + Textseq-id_version
        chr_accession = None
        seq_id_wrap = seq_int.get("Seq-interval_id", {})
        if isinstance(seq_id_wrap, dict):
            seq_id_inner = seq_id_wrap.get("Seq-id", {})
            if isinstance(seq_id_inner, dict):
                # Prefer accession form
                if "Seq-id_other" in seq_id_inner:
                    other = seq_id_inner["Seq-id_other"].get("Textseq-id", {})
                    acc_name = other.get("Textseq-id_accession", "")
                    acc_ver = other.get("Textseq-id_version", "")
                    if acc_name:
                        chr_accession = f"{acc_name}.{acc_ver}" if acc_ver else acc_name
                elif "Seq-id_gi" in seq_id_inner:
                    chr_accession = str(seq_id_inner["Seq-id_gi"])
                elif "Seq-id_genbank" in seq_id_inner:
                    gb = seq_id_inner["Seq-id_genbank"].get("Textseq-id", {})
                    acc_name = gb.get("Textseq-id_accession", "")
                    acc_ver = gb.get("Textseq-id_version", "")
                    if acc_name:
                        chr_accession = f"{acc_name}.{acc_ver}" if acc_ver else acc_name

        if not chr_accession:
            print(f"[ncbi] gene {gene_id} has Seq-interval but no parseable chr accession")
            return None

        # Step 3: fetch the region with flanks.
        fetch_start = max(1, gene_start - flank_bp)
        fetch_stop = gene_stop + flank_bp

        print(
            f"[ncbi] fetch_gene_genomic_region: {gene_symbol}/{taxid} → "
            f"{chr_accession}:{fetch_start}-{fetch_stop} strand={strand_val}"
        )

        fetch_seq = Entrez.efetch(
            db="nuccore",
            id=chr_accession,
            seq_start=str(fetch_start),
            seq_stop=str(fetch_stop),
            strand="1" if strand_val != "-" else "2",
            rettype="fasta",
            retmode="text",
        )
        fasta = fetch_seq.read()
        fetch_seq.close()

        if not fasta or not fasta.strip():
            print(f"[ncbi] efetch returned empty fasta for {chr_accession}:{fetch_start}-{fetch_stop}")
            return None

        return {
            "fasta": fasta,
            "accession": chr_accession,
            "gene_start": gene_start,
            "gene_stop": gene_stop,
            "fetch_start": fetch_start,
            "fetch_stop": fetch_stop,
            "strand": strand_val,
            "gene_id": gene_id,
            "flank_bp": flank_bp,
        }

    except Exception as e:
        import traceback
        print(f"[ncbi] fetch_gene_genomic_region failed for {gene_symbol}/{taxid}: {e}")
        print(traceback.format_exc())
        return None
