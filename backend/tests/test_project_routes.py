"""HTTP-level checks for the shared project access preamble (`project_for`)."""
import pytest
from fastapi.testclient import TestClient

from app import access
from app.auth import AuthedUser, verify_token
from app.main import app
from app.routes import files as files_routes
from app.routes import projects as projects_routes
from app.routes import tools as tools_routes


class _Result:
    def __init__(self, data):
        self.data = data
        self.count = None


class FakeSupabase:
    """Chainable stand-in: `.table(name)...execute()` returns canned rows for that table."""

    def __init__(self, tables):
        self.tables, self._name, self._single = tables, None, False

    def table(self, name):
        q = FakeSupabase(self.tables)
        q._name = name
        return q

    def maybe_single(self):
        self._single = True
        return self

    # Record writes so tests can assert on what a route tried to store.
    def insert(self, row):
        self.tables.setdefault("_writes", []).append(("insert", self._name, row))
        return self

    def update(self, patch):
        self.tables.setdefault("_writes", []).append(("update", self._name, patch))
        return self

    def __getattr__(self, _):
        return lambda *a, **k: self

    def execute(self):
        data = self.tables.get(self._name)
        if self._single:
            return _Result(data[0] if data else None)
        return _Result(list(data or []))


@pytest.fixture
def client(monkeypatch):
    tables = {
        "projects": [{"id": "p1", "owner_id": "owner", "visibility": "private"}],
        "project_files": [],
        "project_members": [],
        "tool_runs": [],
    }
    fake = FakeSupabase(tables)
    for mod in (access, files_routes, tools_routes, projects_routes):
        monkeypatch.setattr(mod, "service_client", lambda: fake)
    c = TestClient(app)
    yield c, tables
    app.dependency_overrides.clear()


def as_user(uid):
    app.dependency_overrides[verify_token] = lambda: AuthedUser(uid)


def test_missing_project_is_404(client):
    c, tables = client
    tables["projects"] = []
    as_user("owner")
    r = c.get("/api/projects/nope/files")
    assert (r.status_code, r.json()["detail"]) == (404, "project_not_found")


def test_private_project_files_denied_to_strangers(client):
    c, _ = client
    as_user("stranger")
    r = c.get("/api/projects/demo/files")
    assert (r.status_code, r.json()["detail"]) == (403, "access_denied")


def test_owner_can_list_files(client):
    c, _ = client
    as_user("owner")
    r = c.get("/api/projects/demo/files")
    assert r.status_code == 200 and r.json() == []


def test_public_project_files_readable_by_anyone(client):
    c, tables = client
    tables["projects"][0]["visibility"] = "public"
    as_user("stranger")
    assert c.get("/api/projects/demo/files").status_code == 200


def test_stranger_cannot_create_a_run(client):
    c, _ = client
    as_user("stranger")
    r = c.post("/api/projects/demo/runs", json={"tool": "mafft"})
    assert (r.status_code, r.json()["detail"]) == (403, "access_denied")


def test_editor_can_create_a_run(client):
    c, tables = client
    tables["project_members"] = [{"role": "editor"}]
    tables["tool_runs"] = [{"id": "r1", "tool": "mafft", "status": "queued"}]
    as_user("an-editor")
    r = c.post("/api/projects/demo/runs", json={"tool": "mafft"})
    assert r.status_code == 200 and r.json()["id"] == "r1"


def test_viewer_cannot_create_a_run_but_can_list_runs(client):
    c, tables = client
    tables["project_members"] = [{"role": "viewer"}]
    as_user("a-viewer")
    assert c.post("/api/projects/demo/runs", json={"tool": "mafft"}).status_code == 403
    assert c.get("/api/projects/demo/runs").status_code == 200


def test_unknown_tool_rejected_before_any_lookup(client):
    c, _ = client
    as_user("owner")
    r = c.post("/api/projects/demo/runs", json={"tool": "nope"})
    assert (r.status_code, r.json()["detail"]) == (400, "unknown_tool: nope")


def test_run_listing_denied_to_strangers_on_private_projects(client):
    c, _ = client
    as_user("stranger")
    r = c.get("/api/projects/demo/runs")
    assert (r.status_code, r.json()["detail"]) == (403, "access_denied")


def test_get_project_reports_my_role(client):
    c, tables = client
    tables["project_species"] = []
    tables["targets"] = []
    as_user("owner")
    assert c.get("/api/projects/demo").json()["my_role"] == "owner"
    tables["project_members"] = [{"role": "editor"}]
    as_user("an-editor")
    assert c.get("/api/projects/demo").json()["my_role"] == "editor"
    tables["projects"][0]["visibility"] = "public"
    tables["project_members"] = []
    as_user("passerby")
    assert c.get("/api/projects/demo").json()["my_role"] == "viewer"


# ─── pinning a project to the owner's home page ──────────────────────────

def test_pinned_is_off_by_default_and_optional_on_update():
    from app.routes.projects import ProjectCreate, ProjectUpdate

    assert ProjectCreate(name="x").pinned is False
    assert ProjectCreate(name="x", pinned=True).pinned is True
    assert ProjectUpdate().model_dump(exclude_unset=True) == {}
    assert ProjectUpdate(pinned=False).model_dump(exclude_unset=True) == {"pinned": False}


def test_owner_can_pin_and_unpin(client):
    c, tables = client
    as_user("owner")
    assert c.patch("/api/projects/demo", json={"pinned": True}).status_code == 200
    assert c.patch("/api/projects/demo", json={"pinned": False}).status_code == 200  # False must not be dropped
    patches = [w[2] for w in tables["_writes"] if w[0] == "update" and w[1] == "projects"]
    assert [p["pinned"] for p in patches] == [True, False]


def test_only_the_owner_can_pin(client):
    c, tables = client
    tables["project_members"] = [{"role": "editor"}]
    as_user("an-editor")
    r = c.patch("/api/projects/demo", json={"pinned": True})
    assert (r.status_code, r.json()["detail"]) == (403, "not_owner")
    assert not [w for w in tables.get("_writes", []) if w[0] == "update"]


# ─── deleting a project needs proof ────────────────────────────────────

@pytest.fixture
def delete_env(client, monkeypatch):
    c, tables = client
    tables["projects"][0]["name"] = "Whales"
    state = {"password_login": True, "good_password": "hunter2"}
    monkeypatch.setattr(projects_routes, "_has_password_login", lambda uid: state["password_login"])
    monkeypatch.setattr(
        projects_routes, "_password_is_right", lambda email, pw: pw == state["good_password"]
    )
    app.dependency_overrides[verify_token] = lambda: AuthedUser("owner", "o@example.invalid")
    return c, tables, state


def test_delete_needs_the_password(delete_env):
    c, tables, _ = delete_env
    assert c.post("/api/projects/demo/delete", json={}).json()["detail"] == "password_required"
    r = c.post("/api/projects/demo/delete", json={"password": "nope"})
    assert (r.status_code, r.json()["detail"]) == (403, "wrong_password")
    assert not [w for w in tables.get("_writes", []) if w[0] == "delete"]


def test_delete_with_the_right_password_works(delete_env):
    c, _, _ = delete_env
    r = c.post("/api/projects/demo/delete", json={"password": "hunter2"})
    assert (r.status_code, r.json()) == (200, {"status": "deleted"})


def test_google_only_accounts_type_the_project_name(delete_env):
    c, _, state = delete_env
    state["password_login"] = False
    assert c.get("/api/projects/demo/delete-check").json() == {"method": "name"}
    r = c.post("/api/projects/demo/delete", json={"project_name": "wrong"})
    assert (r.status_code, r.json()["detail"]) == (400, "name_required")
    assert c.post("/api/projects/demo/delete", json={"project_name": "Whales"}).status_code == 200


def test_only_the_owner_can_delete(delete_env):
    c, _, _ = delete_env
    as_user("stranger")
    assert c.post("/api/projects/demo/delete", json={"password": "hunter2"}).status_code == 403
