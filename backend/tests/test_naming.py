import pytest

from app.tools._naming import species_short_code, tool_output_name


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("Arctocephalus gazella", "Agaz"),
        ("Odobenus rosmarus divergens", "Oros"),
        ("Homo", "Homo"),
        (None, "Sp"),
        ("", "Sp"),
    ],
)
def test_species_short_code(name, code):
    assert species_short_code(name) == code


def test_tool_output_name():
    assert tool_output_name("miniprot", "Agaz", "TP53", "protein", "fasta") == (
        "miniprot.Agaz_TP53_protein.fasta"
    )
    assert tool_output_name("mafft", None, "TP53", "protein_alignment") == (
        "mafft.TP53_protein_alignment.fasta"
    )
    assert tool_output_name("x", None, None, "") == "x.output.fasta"
