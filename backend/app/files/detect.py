"""Classify project files: technical format (`mime_hint`) and semantic role (`category`).

Pure functions — no I/O, no framework imports — so they are trivially unit-testable
and reusable from routes, workers and tools alike.
"""
from __future__ import annotations


def detect_mime_hint(filename: str, sample_bytes: bytes | None = None) -> str:
    """Determine the technical format of an uploaded file.
    Extension first, content-sniff as fallback for ambiguous cases."""
    name = filename.lower()
    # Strip a trailing .gz to look at the underlying type
    base = name[:-3] if name.endswith(".gz") else name

    if base.endswith((".fasta", ".fa", ".fna", ".faa", ".ffn", ".frn", ".aln", ".fas")):
        return "fasta"
    if base.endswith((".fastq", ".fq")):
        return "fastq"
    if base.endswith(".pdb"):
        return "pdb"
    if base.endswith((".cif", ".mmcif")):
        return "cif"
    if base.endswith((".newick", ".nwk", ".treefile", ".tree")):
        return "newick"
    if base.endswith((".gff", ".gff3", ".gtf")):
        return "annotation"
    if base.endswith((".gb", ".gbk", ".genbank")):
        return "genbank"
    if base.endswith(".json"):
        return "json"
    if base.endswith((".tsv", ".csv")):
        return "table"
    if name.endswith(".gz"):
        return "gzip"

    # Ambiguous (e.g. .txt, no extension) — sniff content.
    if sample_bytes is None:
        return "other"
    try:
        text_sample = sample_bytes[:2048].decode("utf-8", errors="ignore").lstrip()
    except Exception:
        return "other"

    if text_sample.startswith(">"):
        # FASTA. Could be DNA or protein — we don't separate at mime level;
        # use category() for that.
        return "fasta"
    if text_sample.startswith("@"):
        # Could be FASTQ; check structure (4 lines, second is sequence, third is '+')
        lines = text_sample.split("\n")
        if len(lines) >= 4 and lines[2].startswith("+"):
            return "fastq"
    if text_sample.startswith(("HEADER ", "ATOM  ", "HETATM", "REMARK")):
        return "pdb"
    if text_sample.startswith(("data_", "loop_", "_atom_site")):
        return "cif"
    if text_sample.startswith(("LOCUS  ", "LOCUS\t")):
        return "genbank"
    if text_sample.startswith("("):
        # Could be Newick — minimal sanity check
        if ";" in text_sample[:4096] and ":" in text_sample:
            return "newick"
    if text_sample.startswith(("##gff", "##sequence-region")):
        return "annotation"
    return "other"


def detect_category(filename: str, mime_hint: str, sample_bytes: bytes | None = None) -> str:
    """Semantic role of the file. Computed from mime + filename heuristics.
    Used for picker filtering and UI grouping.

    Categories:
      - assembly_genome: whole-genome FASTA (NCBI assembly or similar)
      - gene_fasta:      single-gene or transcript FASTA
      - protein_fasta:   protein-sequence FASTA
      - cds_fasta:       coding-sequence FASTA
      - aligned_fasta:   multiple alignment (after MAFFT)
      - reads_fastq:     raw sequencing reads
      - structure:       3D structure (PDB/CIF)
      - tree:            phylogenetic tree
      - annotation:      GFF/GenBank
      - results:         JSON/TSV from tool outputs
      - other:           anything else
    """
    name = filename.lower()

    if mime_hint == "fastq":
        return "reads_fastq"
    if mime_hint == "pdb" or mime_hint == "cif":
        return "structure"
    if mime_hint == "newick":
        return "tree"
    if mime_hint in ("annotation", "genbank"):
        return "annotation"
    if mime_hint in ("json", "table"):
        return "results"

    if mime_hint == "fasta":
        # Heuristic by filename
        if "genomic" in name or "_assembly" in name or "wgs" in name:
            return "assembly_genome"
        if ".protein" in name or "_aa" in name or name.endswith(".faa") or name.endswith(".faa.gz"):
            return "protein_fasta"
        if ".cds" in name or "_cds" in name or name.endswith((".fna", ".ffn", ".frn")):
            return "cds_fasta"
        if "aligned" in name or "alignment" in name or "_aln" in name or name.endswith(".aln"):
            return "aligned_fasta"
        # Sniff: protein chars vs DNA chars in the first record
        if sample_bytes:
            try:
                txt = sample_bytes[:8192].decode("utf-8", errors="ignore")
            except Exception:
                txt = ""
            seq_chunk = []
            in_record = False
            for line in txt.split("\n"):
                if line.startswith(">"):
                    if in_record:
                        break
                    in_record = True
                    continue
                if in_record:
                    seq_chunk.append(line.strip().upper())
                    if sum(len(s) for s in seq_chunk) > 400:
                        break
            if seq_chunk:
                seq = "".join(seq_chunk)
                if seq:
                    dna_chars = sum(1 for c in seq if c in "ACGTN-")
                    if dna_chars / len(seq) > 0.9:
                        return "gene_fasta"
                    return "protein_fasta"
        return "gene_fasta"

    return "other"


# Tool outputs declare a `kind`; this maps it to the stored `mime_hint`.
OUTPUT_KIND_TO_MIME_HINT: dict[str, str] = {
    "fastq": "fastq",
    "fasta": "fasta",
    "aligned_fasta": "fasta",
    "newick": "newick",
    "pdb": "pdb",
    "cif": "cif",
    "text": "other",
    "gff": "annotation",
    "gff3": "annotation",
}


def mime_hint_for_output_kind(kind: str) -> str:
    return OUTPUT_KIND_TO_MIME_HINT.get(kind, "other")
