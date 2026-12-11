"""Serving the tree pack: caching headers, safety of paths, and search."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes import tree_pack
from app.taxpack import build
from tests.test_taxpack import _tree


@pytest.fixture
def pack(tmp_path, monkeypatch):
    root = tmp_path / "packs"
    out = root / "20261118-120000"
    build.write_pack(_tree(), out, max_tile=4, min_stub=2)
    (root / "latest.json").write_text(json.dumps({"version": out.name}))
    monkeypatch.setattr(tree_pack, "_root", lambda: root)
    return TestClient(app), out.name, out


def test_manifest_names_the_current_version_and_is_revalidated(pack):
    c, version, out = pack
    r = c.get("/api/tree/pack/manifest")
    assert r.status_code == 200 and r.json()["version"] == version
    assert r.headers["cache-control"] == "no-cache"


def test_skeleton_and_tiles_are_sent_precompressed_and_cached_forever(pack):
    c, version, out = pack
    r = c.get(f"/api/tree/pack/{version}/skeleton")
    assert r.status_code == 200
    assert r.headers["cache-control"].startswith("public, max-age=31536000")
    assert r.headers["content-encoding"] == "gzip"
    sk = r.json()  # the client library already un-gzipped it, so this proves it is valid gzip JSON
    stub = next(t for t, f in zip(sk["t"], sk["f"], strict=True) if f & build.FLAG_STUB)
    tile = c.get(f"/api/tree/pack/{version}/tiles/{stub}")
    assert tile.status_code == 200 and tile.json()["t"][0] == stub
    # sent exactly as stored: the advertised length is the size of the gzip file on disk
    assert int(tile.headers["content-length"]) == (out / "tiles" / f"{stub}.json.gz").stat().st_size


def test_unknown_or_hostile_versions_and_tiles_are_404(pack):
    c, version, _ = pack
    assert c.get("/api/tree/pack/20990101-000000/skeleton").status_code == 404
    assert c.get("/api/tree/pack/..%2F..%2Fetc/skeleton").status_code == 404
    assert c.get(f"/api/tree/pack/{version}/tiles/123456789").status_code == 404
    assert c.get(f"/api/tree/pack/{version}/tiles/abc").status_code == 422


def test_search_by_prefix_finds_scientific_common_and_folded_names(pack):
    c, _, _ = pack
    names = lambda q: [r["name"] for r in c.get("/api/tree/search", params={"q": q}).json()["results"]]  # noqa: E731
    assert sorted(names("homo")) == ["Homo", "Homo sapiens"]
    assert names("chimp") == ["chimpanzee"]
    hit = c.get("/api/tree/search", params={"q": "escherichia"}).json()["results"][0]
    assert hit["taxid"] == 561 and hit["target"] == 562 and hit["rank"] == "genus"


def test_search_rejects_too_short_queries_and_no_pack_is_a_clear_404(tmp_path, monkeypatch):
    c = TestClient(app)
    assert c.get("/api/tree/search", params={"q": "ab"}).status_code == 422
    monkeypatch.setattr(tree_pack, "_root", lambda: tmp_path / "nothing")
    r = c.get("/api/tree/pack/manifest")
    assert (r.status_code, r.json()["detail"]) == (404, "tree_pack_not_built")
