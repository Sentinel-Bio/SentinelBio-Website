"""The tree pack: filtering, chain compression, numbering, tiling and the name index."""
import gzip
import json
import sqlite3

from app.taxpack import build

# id, parent, rank, scientific name, optional common name
FAKE = [
    (131567, 1, "cellular root", "cellular organisms", None),
    (2, 131567, "domain", "Bacteria", None),
    (1224, 2, "phylum", "Proteobacteria", None),
    (561, 1224, "genus", "Escherichia", None),
    (562, 561, "species", "Escherichia coli", "E. coli"),
    (99, 2, "no rank", "unclassified Bacteria", None),            # a catch-all folder: dropped whole
    (98, 99, "species", "Gammaproteobacteria sp. 12", None),
    (97, 99, "species", "Nicelooking name", None),                # real-looking, but inside a bag
    (2759, 131567, "domain", "Eukaryota", None),
    (33208, 2759, "kingdom", "Metazoa", None),
    (7711, 33208, "phylum", "Chordata", None),
    (40674, 7711, "class", "Mammalia", "mammals"),
    (9443, 40674, "order", "Primates", "primates"),
    (9605, 9443, "genus", "Homo", None),
    (9606, 9605, "species", "Homo sapiens", "human"),
    (63221, 9606, "subspecies", "Homo sapiens neanderthalensis", None),  # below species: ignored
    (9596, 9443, "genus", "Pan", None),
    (9598, 9596, "species", "Pan troglodytes", "chimpanzee"),
    (9597, 9596, "species", "Pan paniscus", "bonobo"),
    (9989, 40674, "order", "Rodentia", None),
    (10088, 9989, "genus", "Mus", None),
    (10090, 10088, "species", "Mus musculus", "house mouse"),
    (10095, 10088, "species", "Mus sp. 1", None),                 # placeholder: dropped
    (10114, 9989, "genus", "Rattus", None),
    (10116, 10114, "species", "Rattus norvegicus", "brown rat"),
]


def _tax(fake=FAKE):
    nodes = [f"{i}\t|\t{p}\t|\t{r}\t|\t\t|\n" for i, p, r, _, _ in fake]
    names = []
    for i, _, _, sci, common in fake:
        names.append(f"{i}\t|\t{sci}\t|\t\t|\tscientific name\t|\n")
        names.append(f"{i}\t|\t{sci} syn\t|\t\t|\tsynonym\t|\n")
        if common:
            names.append(f"{i}\t|\t{common}\t|\t\t|\tgenbank common name\t|\n")
    tax = build.parse_nodes(nodes)
    build.parse_names(names, tax)
    return tax


def _tree():
    return build.build_tree(_tax())


def test_placeholders_subspecies_and_empty_branches_are_dropped():
    t = _tree()
    names = set(t.name)
    assert "Mus sp. 1" not in names and "Gammaproteobacteria sp. 12" not in names
    assert "Nicelooking name" not in names  # inside "unclassified Bacteria"
    assert "Homo sapiens neanderthalensis" not in names
    assert "unclassified Bacteria" not in names
    assert t.n[0] == 6  # coli, sapiens, troglodytes, paniscus, musculus, norvegicus


def test_single_child_chains_are_folded_into_one_edge():
    t = _tree()
    i = t.name.index("Mammalia")
    assert [n for n, _ in t.via[i]] == ["Eukaryota", "Metazoa", "Chordata"]
    assert t.parent[i] == 0
    coli = t.name.index("Escherichia coli")  # Bacteria > Proteobacteria > Escherichia > coli
    assert [n for n, _ in t.via[coli]] == ["Bacteria", "Proteobacteria", "Escherichia"]
    assert t.common[coli] == "E. coli"


def test_numbering_gives_every_node_a_contiguous_slice_of_species():
    t = _tree()
    for i in range(len(t.taxid)):
        kids = [j for j in range(len(t.taxid)) if t.parent[j] == i]
        if kids:
            assert t.n[i] == sum(t.n[j] for j in kids)
            assert t.h[i] == 1 + max(t.h[j] for j in kids)
            assert sorted(t.lo[j] for j in kids)[0] == t.lo[i]
            spans = sorted((t.lo[j], t.lo[j] + t.n[j]) for j in kids)
            assert all(a[1] == b[0] for a, b in zip(spans, spans[1:], strict=False))  # no gaps, no overlap
        else:
            assert t.n[i] == 1 and t.h[i] == 0
    assert t.lo[0] == 0 and t.lo[0] + t.n[0] == 6
    # siblings are ordered by name
    kids = [j for j in range(len(t.taxid)) if t.parent[j] == t.name.index("Mammalia")]
    assert [t.name[j] for j in kids] == ["Primates", "Rodentia"]


def _assemble(out):
    """What a client does: skeleton plus every tile -> {taxid: (parent taxid, n, lo)}."""
    def read(path):
        return json.loads(gzip.open(path).read())

    nodes, stubs = {}, []
    for name in ["skeleton.json.gz"] + [f"tiles/{p.name}" for p in sorted((out / "tiles").glob("*.gz"))]:
        d = read(out / name)
        for k, tid in enumerate(d["t"]):
            parent = d["t"][d["p"][k]] if d["p"][k] >= 0 else None
            if name == "skeleton.json.gz" and d["f"][k] & build.FLAG_STUB:
                stubs.append(tid)
            if tid in nodes and parent is None:  # a tile root repeats its stub: same record
                assert nodes[tid][1:] == (d["n"][k], d["s"][k])
                continue
            nodes[tid] = (parent, d["n"][k], d["s"][k])
    return nodes, stubs


def test_tiling_splits_the_tree_without_losing_or_duplicating_anything(tmp_path):
    t = _tree()
    m = build.write_pack(t, tmp_path / "v1", max_tile=4, min_stub=2, page_taxids={9606})
    nodes, stubs = _assemble(tmp_path / "v1")
    assert m["tiles"] >= 1 and set(stubs)  # something was actually split off
    assert len(nodes) == len(t.taxid)  # every node is reachable, none twice
    for i, tid in enumerate(t.taxid):
        parent = t.taxid[t.parent[i]] if t.parent[i] >= 0 else None
        assert nodes[tid] == (parent, t.n[i], t.lo[i])
    sk = json.loads(gzip.open(tmp_path / "v1" / "skeleton.json.gz").read())
    assert len(sk["t"]) < len(t.taxid)  # the skeleton is smaller than the tree
    # every stub has a tile file, and that tile's first node is the stub itself
    for tid in stubs:
        tile = json.loads(gzip.open(tmp_path / "v1" / "tiles" / f"{tid}.json.gz").read())
        assert tile["t"][0] == tid and tile["p"][0] == -1


def test_page_flag_marks_taxa_with_a_species_page(tmp_path):
    t = _tree()
    build.write_pack(t, tmp_path / "v", max_tile=1000, page_taxids={9606})
    sk = json.loads(gzip.open(tmp_path / "v" / "skeleton.json.gz").read())
    flagged = [tid for tid, f in zip(sk["t"], sk["f"], strict=True) if f & build.FLAG_PAGE]
    assert flagged == [9606]


def test_search_index_finds_names_folded_names_and_common_names(tmp_path):
    t = _tree()
    build.write_pack(t, tmp_path / "v", max_tile=4, min_stub=2)
    db = sqlite3.connect(tmp_path / "v" / "names.sqlite")
    q = "select name, taxid, target, tile from names where lname >= ? and lname < ? order by n desc"
    assert sorted(r[0] for r in db.execute(q, ("homo", "homp"))) == ["Homo", "Homo sapiens"]  # prefix search
    row = db.execute("select taxid, target from names where lname = 'escherichia'").fetchone()
    assert row == (561, 562)  # a folded genus points at the node that represents it
    assert db.execute("select taxid from names where lname = 'chimpanzee'").fetchone() == (9598,)
    assert db.execute("select count(*) from names where lname = 'mus sp. 1'").fetchone() == (0,)


def test_bag_names():
    assert build.is_bag_name("unclassified Bacteria") and build.is_bag_name("environmental samples")
    assert build.is_bag_name("Bacteria environmental samples") and build.is_bag_name("uncultured archaeon")
    assert not build.is_bag_name("Bacteria incertae sedis") and not build.is_bag_name("Unclassifiedus rex")


def test_placeholder_names():
    assert build.is_placeholder_name("Acidobacteria bacterium RBG_16_64_8")
    assert build.is_placeholder_name("Acidobacteria bacterium")
    assert build.is_placeholder_name("Methanobacteriales archaeon")
    assert not build.is_placeholder_name("Candidatus Pelagibacter ubique")


# ─── the two-domain tree ────────────────────────────────────────────────────

ARCHAEA = [
    (131567, 1, "cellular root", "cellular organisms", None),
    (2157, 131567, "domain", "Archaea", None),
    (1935183, 2157, "kingdom", "Promethearchaeati", None),
    (1936272, 1935183, "phylum", "Candidatus Heimdallarchaeota", None),
    (1936299, 1936272, "species", "Candidatus Heimdallarchaeum alpha", None),
    (1936300, 1935183, "phylum", "Candidatus Odinarchaeota", None),
    (1936301, 1936300, "species", "Candidatus Odinarchaeum beta", None),
    (2183, 2157, "kingdom", "Methanobacteriati", None),            # a second kingdom keeps Archaea visible
    (2184, 2183, "species", "Methanobacterium gamma", None),
    (2, 131567, "domain", "Bacteria", None),
    (562, 2, "species", "Escherichia coli", None),
    (561, 2, "species", "Escherichia fergusonii", None),
    (2759, 131567, "domain", "Eukaryota", None),
    (9606, 2759, "species", "Homo sapiens", None),
    (9598, 2759, "species", "Pan troglodytes", None),
]


def test_two_domain_tree_nests_eukaryotes_inside_archaea_as_sister_of_heimdallarchaeota():
    t = build.build_tree(_tax(ARCHAEA), two_domains=True)
    top = [t.name[i] for i in range(len(t.taxid)) if t.parent[i] == 0]
    assert top == ["Archaea", "Bacteria"]  # two domains, not three
    i = t.name.index("Heimdallarchaeota + Eukaryota")
    assert t.rank[i] == t.ranks.index("clade") and t.taxid[i] in t.synthetic
    under = {t.name[j] for j in range(len(t.taxid)) if t.parent[j] == i}
    assert under == {"Candidatus Heimdallarchaeum alpha", "Eukaryota"}  # sisters
    arch = t.name.index("Archaea")
    assert t.n[arch] == 5 and t.n[0] == 7  # archaea (3) + eukaryotes (2), then bacteria (2)
    assert t.topology == "two-domain"


def test_default_keeps_ncbis_three_domains():
    t = build.build_tree(_tax(ARCHAEA))
    assert [t.name[i] for i in range(len(t.taxid)) if t.parent[i] == 0] == ["Archaea", "Bacteria", "Eukaryota"]
    assert not t.synthetic and t.topology == "ncbi"


def test_two_domain_is_skipped_when_the_asgard_group_is_missing():
    fake = [r for r in ARCHAEA if r[0] not in (1936272, 1936299)]
    t = build.build_tree(_tax(fake), two_domains=True)
    assert [t.name[i] for i in range(len(t.taxid)) if t.parent[i] == 0].count("Eukaryota") == 1  # untouched


def test_the_placeholder_is_flagged_in_the_pack(tmp_path):
    t = build.build_tree(_tax(ARCHAEA), two_domains=True)
    m = build.write_pack(t, tmp_path / "v", max_tile=1000)
    assert m["topology"] == "two-domain"
    sk = json.loads(gzip.open(tmp_path / "v" / "skeleton.json.gz").read())
    flagged = [nm for nm, f in zip(sk["nm"], sk["f"], strict=True) if f & build.FLAG_SYNTHETIC]
    assert flagged == ["Heimdallarchaeota + Eukaryota"]
