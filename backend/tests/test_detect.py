import pytest

from app.files.detect import detect_category, detect_mime_hint, mime_hint_for_output_kind


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("genome.fna", "fasta"),
        ("reads.fastq.gz", "fastq"),
        ("model.pdb", "pdb"),
        ("model.mmcif", "cif"),
        ("tree.treefile", "newick"),
        ("genes.gff3", "annotation"),
        ("rec.gbk", "genbank"),
        ("res.json", "json"),
        ("stats.tsv", "table"),
        ("archive.tar.gz", "gzip"),
        ("notes.txt", "other"),
    ],
)
def test_mime_hint_by_extension(filename, expected):
    assert detect_mime_hint(filename) == expected


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (b">seq1\nACGT\n", "fasta"),
        (b"@r1\nACGT\n+\nIIII\n", "fastq"),
        (b"ATOM  1  N   MET A   1\n", "pdb"),
        (b"LOCUS       X\n", "genbank"),
        (b"(a:1,b:2);\n", "newick"),
        (b"hello\n", "other"),
    ],
)
def test_mime_hint_sniffs_ambiguous_files(sample, expected):
    assert detect_mime_hint("mystery.txt", sample) == expected


def test_category_from_mime_and_name():
    assert detect_category("x.pdb", "pdb") == "structure"
    assert detect_category("x.nwk", "newick") == "tree"
    assert detect_category("GCF_1_genomic.fna", "fasta") == "assembly_genome"
    assert detect_category("x.faa", "fasta") == "protein_fasta"
    assert detect_category("run_aligned.fasta", "fasta") == "aligned_fasta"


def test_category_sniffs_protein_vs_dna():
    dna = b">a\n" + b"ACGT" * 50
    protein = b">a\n" + b"MKVLAAGIVGLLLAQP" * 10
    assert detect_category("x.fasta", "fasta", dna) == "gene_fasta"
    assert detect_category("x.fasta", "fasta", protein) == "protein_fasta"


def test_output_kind_mapping_defaults_to_other():
    assert mime_hint_for_output_kind("aligned_fasta") == "fasta"
    assert mime_hint_for_output_kind("never-heard-of-it") == "other"
