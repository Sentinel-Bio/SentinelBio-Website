"""Bulk import: planning, placeholder filtering, never overwriting, and the disk guard."""
import pytest

from app import bulk_import
from app.bulk_import import DiskBudget, DiskBudgetError, run_bulk_fetch, to_row
from app.sources.ncbi import bulk

# ─── placeholder names ────────────────────────────────────────────────────

@pytest.mark.parametrize("name,expected", [
    ("Canis sp. 70-TX-03", True),
    ("Mus cf. musculus", True),
    ("unclassified Rodentia", True),
    ("Canis lupus", False),
    ("Vulpes zerda", False),
    ("Panthera leo x Panthera tigris", False),  # hybrids are real taxa
])
def test_is_placeholder(name, expected):
    assert bulk.is_placeholder(name) is expected


# ─── row shape ────────────────────────────────────────────────────────────

def test_to_row_keeps_identity_and_lineage_only():
    row = to_row({
        "taxid": 9627, "scientific_name": "Vulpes vulpes", "rank": "species", "common_name": "red fox",
        "taxonomy_map": {"class": "Mammalia"}, "lineage": [{"rank": "class", "name": "Mammalia", "taxid": 40674}],
        "common_names": ["red fox"], "division": "Mammals", "genetic_code": "Standard",
    })
    assert row["ncbi_tax_id"] == 9627 and row["taxonomy"] == {"class": "Mammalia"}
    assert row["data"]["lineage"][0]["taxid"] == 40674 and row["data"]["source"] == "ncbi-bulk"
    assert "image" not in row  # no heavy fields are stored


# ─── disk guard ───────────────────────────────────────────────────────────

class _Disk(DiskBudget):
    """A budget whose free space we control."""

    def __init__(self, free_gb, **kw):
        super().__init__(**kw)
        self.now = int(free_gb * 1024**3)

    def free(self):
        return self.now


def test_tiny_job_is_allowed_even_when_already_below_the_floor():
    _Disk(75, floor_gb=100).begin(estimated_mb=20)  # 75 GB free < 100 GB floor, but 20 MB is harmless


def test_big_job_is_refused_below_the_floor():
    with pytest.raises(DiskBudgetError, match="below the 100 GB floor"):
        _Disk(100.05, floor_gb=100, growth_mb=1000, tiny_mb=50).begin(estimated_mb=200)


def test_job_over_the_growth_budget_is_refused_up_front():
    with pytest.raises(DiskBudgetError, match="budget"):
        _Disk(500, growth_mb=100).begin(estimated_mb=150)


def test_growth_is_checked_while_running():
    d = _Disk(200, growth_mb=100)
    d.begin(estimated_mb=10)
    d.now -= 50 * 1024**2
    d.check()  # 50 MB used: fine
    d.now -= 80 * 1024**2
    with pytest.raises(DiskBudgetError):
        d.check()  # 130 MB used: over budget


# ─── the whole flow with fakes ────────────────────────────────────────────

class _Resp:
    def __init__(self, data):
        self.data = data


class _Table:
    def __init__(self, client, name):
        self.c, self.name, self.mode, self.rng = client, name, "select", (0, 0)

    def select(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def range(self, a, b):
        self.rng = (a, b)
        return self

    def upsert(self, rows, **kw):
        self.mode = "upsert"
        self.c.upserts.append((rows, kw))
        return self

    def delete(self):
        self.mode = "delete"
        return self

    def neq(self, *a):
        return self

    def execute(self):
        if self.mode == "delete":
            self.c.deleted.append(self.name)
            return _Resp([])
        if self.mode == "select":
            a, b = self.rng
            return _Resp([{"ncbi_tax_id": i} for i in sorted(self.c.existing)][a : b + 1])
        return _Resp([])


class _Client:
    def __init__(self, existing):
        self.existing, self.upserts, self.deleted = set(existing), [], []

    def table(self, name):
        return _Table(self, name)


def _taxon(i, name):
    return {"taxid": i, "scientific_name": name, "rank": "species", "common_name": None,
            "taxonomy_map": {}, "lineage": [], "common_names": [], "division": None, "genetic_code": None}


@pytest.fixture
def ncbi(monkeypatch):
    monkeypatch.setattr(bulk, "search_taxids", lambda term, **k: [1, 2, 3, 4, 5])
    fetched = []

    def fake_fetch(ids, **k):
        fetched.append(list(ids))
        yield [_taxon(i, "Canis sp. 9" if i == 4 else f"Genus species{i}") for i in ids]

    monkeypatch.setattr(bulk, "fetch_taxa", fake_fetch)
    return fetched


def test_only_missing_taxa_are_fetched_and_written_without_overwriting(ncbi):
    client = _Client(existing={2})
    out = run_bulk_fetch(40674, client=client, budget=_Disk(500))
    assert ncbi == [[1, 3, 4, 5]]  # taxid 2 is already stored
    rows, kw = client.upserts[0]
    assert [r["ncbi_tax_id"] for r in rows] == [1, 3, 5]  # the "sp." placeholder (4) is skipped
    assert kw == {"on_conflict": "ncbi_tax_id", "ignore_duplicates": True}  # never overwrite
    assert out["inserted"] == 3 and out["skipped_placeholders"] == 1 and out["already_stored"] == 1
    assert client.deleted == ["tree_layouts"]  # cached layout invalidated once data changed


def test_dry_run_writes_nothing(ncbi):
    client = _Client(existing=set())
    out = run_bulk_fetch(40674, client=client, budget=_Disk(500), dry_run=True)
    assert out["dry_run"] and out["to_fetch"] == 5 and out["estimated_mb"] > 0
    assert ncbi == [] and client.upserts == [] and client.deleted == []


def test_nothing_to_do_when_everything_is_stored(ncbi):
    client = _Client(existing={1, 2, 3, 4, 5})
    out = run_bulk_fetch(40674, client=client, budget=_Disk(500))
    assert out["to_fetch"] == 0 and client.upserts == []


def test_guard_refusal_happens_before_any_download(ncbi):
    with pytest.raises(DiskBudgetError):
        run_bulk_fetch(40674, client=_Client(set()), budget=_Disk(500, growth_mb=0.001))
    assert ncbi == []


def test_module_exposes_the_cli_entry():
    assert callable(bulk_import.main)
