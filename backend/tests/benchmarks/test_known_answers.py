"""Known-answer validation of the analysis tools. Expected values are hand-derived."""
import math
import shutil

import pytest

from app.tools import domain_diversity as dd
from app.tools import mutation_map as mm
from app.tools import popstats as ps
from app.tools import translate_dna as td

# ── mutation_map: positions must be carried through alignment gaps ───────────
#
#   col:      1 2 3 4 5 6 7 8
#   Ref:      M - E E P Q S D     ungapped positions: M1 E2 E3 P4 Q5 S6 D7
#   Mouse:    M K E E P Q S D     Mouse has an extra K, so every later residue is +1
#   Seal:     M - E T P Q S D     E3 replaced by T
MUT_ALN = ">Ref\nM-EEPQSD\n>Mouse\nMKEEPQSD\n>Seal\nM-ETPQSD\n"


def _mutmap(hotspots):
    r = mm._run_mutation_map(MUT_ALN, {"reference": "Ref", "hotspots": hotspots}, "t")
    return {(row["hotspot"], row["sequence"]): row for row in r["rows"]}, r


def test_mutation_map_shifts_positions_through_gaps():
    rows, _ = _mutmap("E3")
    # Ref E3 sits in alignment column 4. Mouse has one more residue before it → pos 4.
    assert rows[("E3", "Ref")]["sequence_position"] == 3
    assert rows[("E3", "Mouse")]["sequence_position"] == 4
    assert rows[("E3", "Seal")]["sequence_position"] == 3


def test_mutation_map_reports_substitutions():
    rows, r = _mutmap("E3")
    assert rows[("E3", "Mouse")]["sequence_residue"] == "E"
    assert rows[("E3", "Seal")]["sequence_residue"] == "T"
    # 2 of 3 sequences keep the reference residue → 2/3.
    assert r["conservation_summary"][0]["fraction_conserved"] == pytest.approx(2 / 3)


def test_mutation_map_downstream_column():
    rows, _ = _mutmap("5")  # Ref Q5 → alignment column 6; Mouse pos 6, Seal pos 5
    assert rows[("5", "Mouse")]["sequence_position"] == 6
    assert rows[("5", "Seal")]["sequence_position"] == 5


# ── domain_diversity: per-region conservation ────────────────────────────────
#
#   A: AAAAA CCCCC GGGGG
#   B: AAAAA CCCCT GGGGA     col 10 C→T, col 15 G→A
#   C: AAAAA CCCCC GGGGA     col 15 G→A
#
# Whole alignment (15 cols): polymorphic cols = {10, 15} → 2; conserved = 13/15.
# Pairwise identity: A-B 13/15, A-C 14/15, B-C 14/15 → mean (13+14+14)/45 = 41/45.
# R1 (cols 1-5): invariant → identity 1.0.
# R2 (cols 6-10): one polymorphic col; A-B 4/5, A-C 5/5, B-C 4/5 → 13/15.
DIV_ALN = ">A\nAAAAACCCCCGGGGG\n>B\nAAAAACCCCTGGGGA\n>C\nAAAAACCCCCGGGGA\n"


def _regions():
    r = dd._run_domain_diversity(DIV_ALN, {"reference": "A", "regions": "R1:1-5, R2:6-10"}, "t")
    return {x["region"]: x for x in r["regions"]}


def test_domain_diversity_whole_alignment():
    w = _regions()["WHOLE"]
    assert w["n_polymorphic"] == 2
    assert w["fraction_conserved"] == pytest.approx(13 / 15)
    assert w["pairwise_identity"] == pytest.approx(41 / 45)


def test_domain_diversity_invariant_domain_is_perfectly_conserved():
    r1 = _regions()["R1"]
    assert (r1["n_polymorphic"], r1["fraction_conserved"], r1["mean_entropy"]) == (0, 1.0, 0.0)
    assert r1["pairwise_identity"] == 1.0


def test_domain_diversity_variable_domain():
    r2 = _regions()["R2"]
    assert r2["n_polymorphic"] == 1 and r2["n_singleton"] == 1
    assert r2["fraction_conserved"] == pytest.approx(4 / 5)
    assert r2["pairwise_identity"] == pytest.approx(13 / 15)


def test_domain_diversity_inside_vs_outside_partition():
    regs = _regions()
    # R1 + R2 + OUTSIDE (cols 11-15) must tile the 15 columns exactly once.
    assert regs["R1"]["n_columns"] + regs["R2"]["n_columns"] + regs["OUTSIDE_DOMAINS"]["n_columns"] == 15
    # Entropy of a column with allele counts (2,1) of 3 sequences:
    # H = -(2/3 log2 2/3 + 1/3 log2 1/3) = 0.9183 bits; averaged over 5 columns = 0.1837 bits;
    # the tool reports natural-log units: 0.9183*ln2/5 = 0.1273.
    assert regs["R2"]["mean_entropy"] == pytest.approx(0.9183 * math.log(2) / 5, abs=1e-3)


# ── popstats on the same alignment ───────────────────────────────────────────
# S = 2. π = mean pairwise differences per site = ((2 + 1 + 1)/3)/15.
def test_popstats_known_values():
    s = ps._compute_stats(DIV_ALN)
    assert s["segregating_sites"] == 2
    assert s["nucleotide_diversity_pi"] == pytest.approx((4 / 3) / 15)
    d = {(p["a"], p["b"]): p["differences"] for p in s["pairwise_distances"]}
    assert d == {("A", "B"): 2, ("A", "C"): 1, ("B", "C"): 1}


# ── translate_dna: ORF finding ───────────────────────────────────────────────
# CC ATG AAA TTT GGG TAA CC : the ORF starts at base 3 (1-based) and reads M K F G stop.
def test_longest_orf_and_translation():
    orf = td._find_longest_orf("CCATGAAATTTGGGTAACC")
    assert orf["protein"] == "MKFG" and orf["start"] == 3 and orf["length_aa"] == 4
    assert td._translate_frame("ATGAAATTTGGGTAA") == ("MKFG", True)


# ── external program invariants (skipped when not installed) ─────────────────
@pytest.mark.skipif(shutil.which("mafft") is None, reason="mafft not installed")
def test_mafft_alignment_never_changes_residues():
    from app.tools import mafft

    seqs = {"s1": "MKVLAAGIVGLLLAQP", "s2": "MKVLAGIVGLLAQP", "s3": "MKVLAAGIVGLLLAQPQ"}
    fasta = "".join(f">{k}\n{v}\n" for k, v in seqs.items())
    out = mafft._run_mafft(fasta, {}, "aln.fasta")
    aligned = out["output_files"][0]["content"]
    records, name = {}, None
    for line in aligned.splitlines():
        if line.startswith(">"):
            name = line[1:].split()[0]
            records[name] = ""
        elif name:
            records[name] += line.strip()
    assert len({len(v) for v in records.values()}) == 1          # rectangular
    assert {k: v.replace("-", "").upper() for k, v in records.items()} == seqs
    assert out["num_sequences"] == 3
