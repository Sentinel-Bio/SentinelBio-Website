"""The tree's info window asks for a short description of a taxon."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes.species import tree as tree_routes


@pytest.fixture(autouse=True)
def _fresh_cache():
    tree_routes._summary_cache.clear()
    yield
    tree_routes._summary_cache.clear()


def _stub(monkeypatch, payload, calls):
    async def fake(name):
        calls.append(name)
        return payload

    monkeypatch.setattr(tree_routes.wikipedia, "fetch_summary", fake)


def test_returns_extract_and_caches_per_name(monkeypatch):
    calls = []
    thumb = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Fox.jpg/320px-Fox.jpg"
    _stub(monkeypatch, {"extract": "Vulpes is a genus of foxes.", "wikipedia_url": "https://en.wikipedia.org/wiki/Fox", "thumbnail_url": thumb}, calls)
    c = TestClient(app)
    r = c.get("/api/species/tree/summary", params={"name": "Vulpes"})
    assert r.status_code == 200 and r.json()["extract"].startswith("Vulpes")
    assert r.json()["url"].endswith("/Fox")
    assert r.json()["image"].endswith("/500px-Fox.jpg")  # resized to suit the window
    c.get("/api/species/tree/summary", params={"name": "vulpes"})  # same name, different case
    assert calls == ["Vulpes"]  # second call served from cache


def test_disambiguation_and_missing_pages_give_no_extract(monkeypatch):
    calls = []
    _stub(monkeypatch, {"extract": "Theria may refer to:"}, calls)
    c = TestClient(app)
    assert c.get("/api/species/tree/summary", params={"name": "Theria"}).json()["extract"] is None
    _stub(monkeypatch, None, calls)
    assert c.get("/api/species/tree/summary", params={"name": "Nonexistentus"}).json()["extract"] is None


def test_name_is_validated():
    c = TestClient(app)
    assert c.get("/api/species/tree/summary", params={"name": "x"}).status_code == 422
    assert c.get("/api/species/tree/summary", params={"name": "a" * 200}).status_code == 422


def test_missing_thumbnail_is_none_and_odd_urls_pass_through():
    assert tree_routes._sized_thumbnail(None) is None
    assert tree_routes._sized_thumbnail("https://example.org/pic.jpg") == "https://example.org/pic.jpg"
