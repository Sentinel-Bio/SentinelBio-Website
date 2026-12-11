import pytest
from fastapi import HTTPException

from app import access
from app.auth import AuthedUser

OWNER = AuthedUser("owner-1")
OTHER = AuthedUser("someone-else")


@pytest.fixture
def role_of(monkeypatch):
    """Control the membership role `role_for_project_sync` reports for non-owners."""
    roles: dict[str, str | None] = {}

    def fake(project, user_id):
        if project.get("owner_id") == user_id:
            return "owner"
        return roles.get(user_id)

    monkeypatch.setattr(access, "role_for_project_sync", fake)
    return roles


def project(visibility="private"):
    return {"id": "p1", "owner_id": "owner-1", "visibility": visibility}


def test_owner_level_allows_only_owner():
    access.check_access(project(), OWNER, "owner")
    with pytest.raises(HTTPException) as e:
        access.check_access(project(), OTHER, "owner")
    assert (e.value.status_code, e.value.detail) == (403, "not_owner")


def test_edit_level_allows_editor_not_viewer(role_of):
    role_of.update({"ed": "editor", "vw": "viewer"})
    access.check_access(project(), AuthedUser("ed"), "edit")
    with pytest.raises(HTTPException) as e:
        access.check_access(project(), AuthedUser("vw"), "edit")
    assert e.value.detail == "access_denied"


def test_read_level_public_vs_private(role_of):
    access.check_access(project("public"), OTHER, "read")
    access.check_access(project("unlisted"), OTHER, "read")
    with pytest.raises(HTTPException):
        access.check_access(project("private"), OTHER, "read")
    role_of["vw"] = "viewer"
    access.check_access(project("private"), AuthedUser("vw"), "read")


def test_custom_denied_detail():
    with pytest.raises(HTTPException) as e:
        access.check_access(project(), OTHER, "owner", denied="nope")
    assert e.value.detail == "nope"


def test_project_for_adds_visibility_column_for_reads(monkeypatch):
    seen = {}

    def fake_load(slug, columns="id, owner_id", *, not_found="project_not_found"):
        seen["columns"] = columns
        return project("public")

    monkeypatch.setattr(access, "load_project", fake_load)
    access.project_for("s", OTHER, "read")
    assert "visibility" in seen["columns"]
    access.project_for("s", OWNER, "edit")
    assert seen["columns"] == "id, owner_id"


def test_load_project_404(monkeypatch):
    class Q:
        def __getattr__(self, _):
            return lambda *a, **k: self
        def execute(self):
            return None

    monkeypatch.setattr(access, "service_client", lambda: Q())
    with pytest.raises(HTTPException) as e:
        access.load_project("missing")
    assert e.value.status_code == 404
