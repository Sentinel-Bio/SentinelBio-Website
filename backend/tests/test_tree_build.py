"""The full tree gives every taxon exactly one parent, even when rows carry lineages of different detail."""
import asyncio

from app.routes.species import tree as tree_routes


class _Resp:
    def __init__(self, data):
        self.data = data


class _Table:
    """select/order/range over a list of rows, honouring the range like PostgREST."""

    def __init__(self, rows):
        self.rows, self.rng = rows, (0, 0)

    def select(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def range(self, a, b):
        self.rng = (a, b)
        return self

    def execute(self):
        a, b = self.rng
        return _Resp(self.rows[a : b + 1])


class _Client:
    def __init__(self, rows):
        self.rows = rows

    def table(self, _):
        return _Table(self.rows)


def lin(rank, name, taxid):
    return {"rank": rank, "name": name, "taxid": taxid}


RICH = [lin("kingdom", "Metazoa", 33208), lin("phylum", "Chordata", 7711), lin("clade", "Amniota", 32524),
        lin("class", "Mammalia", 40674), lin("order", "Primates", 9443)]


def _walk(node, depth=0, out=None):
    out = [] if out is None else out
    out.append((node["name"], depth))
    for c in node["children"]:
        _walk(c, depth + 1, out)
    return out


def test_a_taxon_is_not_drawn_under_two_parents(monkeypatch):
    rows = [
        # detailed lineage (includes the 'Amniota' clade level)
        {"scientific_name": "Homo sapiens", "rank": "species", "ncbi_tax_id": 9606, "taxonomy": {}, "data": {"lineage": RICH}},
        # an older row that only has the flat rank->name map (no clade levels, no TaxIDs)
        {"scientific_name": "Pan troglodytes", "rank": "species", "ncbi_tax_id": 9598,
         "taxonomy": {"kingdom": "Metazoa", "phylum": "Chordata", "class": "Mammalia", "order": "Primates"}, "data": {}},
    ]
    monkeypatch.setattr(tree_routes, "service_client", lambda: _Client(rows))
    tree = asyncio.run(tree_routes._build_full_tree())
    names = [n for n, _ in _walk(tree)]
    assert names.count("Mammalia") == 1 and names.count("Primates") == 1
    assert names.count("Homo sapiens") == 1 and names.count("Pan troglodytes") == 1
    depth = dict(_walk(tree))
    assert depth["Mammalia"] > depth["Amniota"]  # placed via the detailed lineage, under the clade


def test_flat_only_rows_still_build_a_tree(monkeypatch):
    rows = [{"scientific_name": "Pan troglodytes", "rank": "species", "ncbi_tax_id": 9598,
             "taxonomy": {"class": "Mammalia", "order": "Primates"}, "data": {}}]
    monkeypatch.setattr(tree_routes, "service_client", lambda: _Client(rows))
    names = [n for n, _ in _walk(asyncio.run(tree_routes._build_full_tree()))]
    assert names == ["cellular organisms", "Mammalia", "Primates", "Pan troglodytes"]


def test_list_shaped_taxonomy_does_not_crash(monkeypatch):
    rows = [{"scientific_name": "X y", "rank": "species", "ncbi_tax_id": 1, "taxonomy": RICH, "data": {}}]
    monkeypatch.setattr(tree_routes, "service_client", lambda: _Client(rows))
    assert asyncio.run(tree_routes._build_full_tree())["name"] == "cellular organisms"
