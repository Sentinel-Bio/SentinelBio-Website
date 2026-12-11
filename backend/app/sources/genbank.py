"""GenBank record parsing helpers (Biopython)."""
from __future__ import annotations

from io import StringIO
from typing import Any

from Bio import SeqIO


def extract_first_cds(genbank_text: str) -> dict[str, Any] | None:
    """Parse a GenBank record and return the first CDS feature with its
    spliced nucleotide sequence + translation.

    Returns: {accession, cds_seq, protein_seq, cds_coords, gene}
    or None if no CDS found.

    Uses Biopython for the parse — robust for joined CDS (multi-exon)."""
    try:
        record = next(SeqIO.parse(StringIO(genbank_text), "genbank"))
    except (StopIteration, Exception) as e:
        raise ValueError(f"GenBank parse failed: {e}") from e

    cds_feature = None
    for f in record.features:
        if f.type == "CDS":
            cds_feature = f
            break
    if cds_feature is None:
        return None

    # cds_feature.location.extract() handles joined locations (splicing) and
    # strand orientation correctly. This IS the spliced CDS as it appears
    # in mRNA, in the coding direction.
    cds_seq_obj = cds_feature.location.extract(record.seq)
    cds_seq = str(cds_seq_obj).upper()

    # Translation: prefer the /translation qualifier (NCBI's canonical answer)
    # over translating ourselves — they've already handled alternative starts,
    # selenocysteine, etc.
    qual_translation = cds_feature.qualifiers.get("translation", [None])[0]
    if qual_translation:
        protein_seq = qual_translation
    else:
        protein_seq = str(cds_seq_obj.translate(to_stop=True))

    gene = cds_feature.qualifiers.get("gene", [None])[0]
    product = cds_feature.qualifiers.get("product", [None])[0]

    return {
        "accession": record.id,
        "cds_seq": cds_seq,
        "protein_seq": protein_seq,
        "cds_coords": str(cds_feature.location),
        "gene": gene,
        "product": product,
    }
