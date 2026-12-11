"""Guards the public API surface: the route table must not change by accident."""
from app.main import app

EXPECTED_PREFIXES = {
    "/api/species", "/api/projects", "/api/admin", "/api/tree", "/health", "/me", "/protected",
}


def _paths():
    return {(m, r.path) for r in app.routes for m in (getattr(r, "methods", None) or [])}


def test_core_routes_exist():
    paths = _paths()
    for method, path in [
        ("GET", "/health"),
        ("GET", "/api/projects"),
        ("GET", "/api/projects/{slug}"),
        ("POST", "/api/projects/{slug}/runs"),
        ("GET", "/api/projects/{slug}/files"),
        ("POST", "/api/projects/{slug}/files/fetch-ncbi-gene"),
        ("POST", "/api/projects/{slug}/files/fetch-ncbi-assembly"),
        ("GET", "/api/projects/{slug}/members"),
        ("GET", "/api/projects/tools/registry"),
    ]:
        assert (method, path) in paths, (method, path)


def test_every_route_is_under_a_known_prefix():
    for _, path in _paths():
        if path.startswith(("/docs", "/redoc", "/openapi")):
            continue
        assert any(path == p or path.startswith(p + "/") for p in EXPECTED_PREFIXES), path
