"""Project endpoints — user-owned research projects referencing species.

(Formerly 'collections'. Migrated in Phase 1 of the research workspace.)
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from slugify import slugify

from app.access import project_for, role_for_project_sync
from app.auth import RequireUser
from app.supabase_client import service_client

router = APIRouter(prefix="/projects", tags=["projects"])


# ─── payload shapes ────────────────────────────────────────────────────

class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    notes: str | None = None
    visibility: str = Field(default="private", pattern="^(private|unlisted|public)$")
    research_question: str | None = None
    hypotheses: list[str] | None = None
    objectives: list[str] | None = None
    status: str = Field(default="planning", pattern="^(planning|active|paused|done|archived)$")
    # Show this project on the owner's home page.
    pinned: bool = False

class FolderLabelUpdate(BaseModel):
    folder_label: str | None = None

class StructureRef(BaseModel):
    name: str
    source: str = Field(pattern="^(upload|rcsb|alphafold)$")
    pdb_id: str | None = None
    subpath: str | None = None
    format: str = "pdb"  # pdb | cif | mmcif
    description: str | None = None
    added_at: str | None = None


class StructureRefsUpdate(BaseModel):
    structure_refs: list[StructureRef]

class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    notes: str | None = None
    visibility: str | None = Field(default=None, pattern="^(private|unlisted|public)$")
    research_question: str | None = None
    hypotheses: list[str] | None = None
    objectives: list[str] | None = None
    status: str | None = Field(default=None, pattern="^(planning|active|paused|done|archived)$")
    pinned: bool | None = None


class SpeciesRef(BaseModel):
    species_id: str | None = None
    ncbi_tax_id: int | None = None
    role: str = "primary"
    notes: str | None = None


class SpeciesRoleUpdate(BaseModel):
    role: str | None = None
    notes: str | None = None


class TargetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(pattern="^(gene|protein|exon|region|primer|marker|transcript|domain|other)$")
    gene_symbol: str | None = None
    accession: str | None = None
    region: str | None = None
    species_id: str | None = None
    notes: str | None = None
    sort_order: int = 0

class NarrativeUpdate(BaseModel):
    narrative: str


class WorkflowStepCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    kind: str = Field(pattern="^(manual|external_tool|backend_job|file_upload|review)$")
    status: str = Field(default="pending", pattern="^(pending|in_progress|blocked|done|skipped)$")
    sort_order: int = 0
    external_url: str | None = None
    external_tool_name: str | None = None
    backend_job_type: str | None = None
    backend_job_params: dict[str, Any] | None = None
    input_refs: list[dict[str, Any]] | None = None
    output_data: dict[str, Any] | None = None
    notes: str | None = None


class WorkflowStepUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    kind: str | None = Field(default=None, pattern="^(manual|external_tool|backend_job|file_upload|review)$")
    status: str | None = Field(default=None, pattern="^(pending|in_progress|blocked|done|skipped)$")
    sort_order: int | None = None
    external_url: str | None = None
    external_tool_name: str | None = None
    backend_job_type: str | None = None
    backend_job_params: dict[str, Any] | None = None
    input_refs: list[dict[str, Any]] | None = None
    output_data: dict[str, Any] | None = None
    notes: str | None = None


class WorkflowReorder(BaseModel):
    step_ids_in_order: list[str]

class TargetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: str | None = Field(
        default=None,
        pattern="^(gene|protein|exon|region|primer|marker|transcript|domain|other)$",
    )
    gene_symbol: str | None = None
    accession: str | None = None
    region: str | None = None
    species_id: str | None = None
    notes: str | None = None
    sort_order: int | None = None


# ─── helpers ───────────────────────────────────────────────────────────

async def _generate_unique_slug(base: str) -> str:
    client = service_client()
    slug = slugify(base) or "project"
    candidate = slug
    i = 2
    while True:
        result = (
            client.table("projects")
            .select("id")
            .eq("slug", candidate)
            .maybe_single()
            .execute()
        )
        if not result or not result.data:
            return candidate
        candidate = f"{slug}-{i}"
        i += 1


def _now() -> str:
    return datetime.now(UTC).isoformat()


# ─── CRUD ──────────────────────────────────────────────────────────────

@router.get("")
async def list_projects(user: RequireUser) -> list[dict[str, Any]]:
    client = service_client()
    own = (
        client.table("projects")
        .select("*")
        .eq("owner_id", user.id)
        .order("updated_at", desc=True)
        .execute()
    )
    public = (
        client.table("projects")
        .select("*")
        .eq("visibility", "public")
        .neq("owner_id", user.id)
        .order("updated_at", desc=True)
        .limit(50)
        .execute()
    )
    return (own.data or []) + (public.data or [])


@router.post("")
async def create_project(payload: ProjectCreate, user: RequireUser) -> dict[str, Any]:
    slug = await _generate_unique_slug(payload.name)
    client = service_client()
    row = {
        "slug": slug,
        "name": payload.name,
        "description": payload.description,
        "notes": payload.notes,
        "visibility": payload.visibility,
        "owner_id": user.id,
        "research_question": payload.research_question,
        "hypotheses": payload.hypotheses or [],
        "objectives": payload.objectives or [],
        "status": payload.status,
        "pinned": payload.pinned,
        "created_at": _now(),
        "updated_at": _now(),
    }
    result = client.table("projects").insert(row).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="insert_failed")
    return result.data[0]


@router.get("/{slug}")
async def get_project(slug: str, user: RequireUser) -> dict[str, Any]:
    client = service_client()
    project = project_for(slug, user, "read", "*")
    # Tell the UI what this caller may do (owner/editor/viewer) so it can show or
    # hide edit controls consistently with what the endpoints enforce.
    project["my_role"] = role_for_project_sync(project, user.id) or "viewer"

    # Species with roles.
    species_rows = (
        client.table("project_species")
        .select("species_id, role, notes, added_at, structure_refs, species(*)")
        .eq("project_id", project["id"])
        .order("added_at", desc=True)
        .execute()
    )
    species = []
    for row in species_rows.data or []:
        sp = row.get("species")
        if sp:
            sp["_role"] = row.get("role")
            sp["_notes"] = row.get("notes")
            sp["_added_at"] = row.get("added_at")
            sp["_structure_refs"] = row.get("structure_refs") or []
            species.append(sp)
    project["species"] = species
    # Targets.
    targets = (
        client.table("targets")
        .select("*")
        .eq("project_id", project["id"])
        .order("sort_order", desc=False)
        .order("created_at", desc=False)
        .execute()
    )
    project["targets"] = targets.data or []

    return project


@router.patch("/{slug}")
async def update_project(
    slug: str, payload: ProjectUpdate, user: RequireUser
) -> dict[str, Any]:
    client = service_client()
    existing = project_for(slug, user, "owner", not_found="not_found")
    patch = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not patch:
        raise HTTPException(status_code=400, detail="empty_patch")
    patch["updated_at"] = _now()

    result = (
        client.table("projects")
        .update(patch)
        .eq("id", existing["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=500, detail="update_failed")
    return result.data[0]


class DeleteConfirm(BaseModel):
    """Proof that the owner really means it.

    Accounts with a password type it; accounts that only ever signed in with Google have none,
    so they type the project's name instead.
    """

    password: str | None = Field(default=None, max_length=256)
    project_name: str | None = Field(default=None, max_length=300)


def _has_password_login(user_id: str) -> bool:
    """True if the account has an email+password identity (Google-only accounts do not)."""
    resp = service_client().auth.admin.get_user_by_id(user_id)
    identities = getattr(resp.user, "identities", None) or []
    return any(getattr(i, "provider", None) == "email" for i in identities)


def _password_is_right(email: str, password: str) -> bool:
    """Check a password with a throw-away auth client, so no session is stored or reused."""
    from supabase import create_client

    from app.config import get_settings

    s = get_settings()
    try:
        create_client(s.supabase_url, s.supabase_anon_key).auth.sign_in_with_password(
            {"email": email, "password": password}
        )
        return True
    except Exception:
        return False


@router.post("/{slug}/delete")
async def delete_project(slug: str, body: DeleteConfirm, user: RequireUser) -> dict[str, str]:
    """Delete a project for good. Owner only, and only with a password (or the name)."""
    existing = project_for(slug, user, "owner", not_found="not_found")
    if _has_password_login(user.id):
        if not body.password:
            raise HTTPException(status_code=400, detail="password_required")
        if not user.email or not _password_is_right(user.email, body.password):
            raise HTTPException(status_code=403, detail="wrong_password")
    elif (body.project_name or "").strip() != str(existing.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="name_required")
    service_client().table("projects").delete().eq("id", existing["id"]).execute()
    return {"status": "deleted"}


@router.get("/{slug}/delete-check")
async def delete_check(slug: str, user: RequireUser) -> dict[str, str]:
    """Which proof the delete dialog should ask for: ``password`` or ``name``."""
    project_for(slug, user, "owner", not_found="not_found")
    return {"method": "password" if _has_password_login(user.id) else "name"}


# ─── species membership ────────────────────────────────────────────────

@router.post("/{slug}/species")
async def add_species(slug: str, payload: SpeciesRef, user: RequireUser) -> dict[str, Any]:
    if not payload.species_id and not payload.ncbi_tax_id:
        raise HTTPException(status_code=400, detail="need_species_id_or_taxid")

    client = service_client()
    project = project_for(slug, user, "edit")
    species_id = payload.species_id
    if not species_id:
        sp = (
            client.table("species")
            .select("id")
            .eq("ncbi_tax_id", payload.ncbi_tax_id)
            .maybe_single()
            .execute()
        )
        if not sp or not sp.data:
            raise HTTPException(status_code=404, detail="species_not_in_db_yet")
        species_id = sp.data["id"]

    client.table("project_species").upsert(
        {
            "project_id": project["id"],
            "species_id": species_id,
            "role": payload.role,
            "notes": payload.notes,
        },
        on_conflict="project_id,species_id",
    ).execute()

    return {"status": "added", "species_id": species_id, "role": payload.role}


@router.patch("/{slug}/species/{species_id}")
async def update_species_role(
    slug: str,
    species_id: str,
    payload: SpeciesRoleUpdate,
    user: RequireUser,
) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    patch = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not patch:
        raise HTTPException(status_code=400, detail="empty_patch")

    (
        client.table("project_species")
        .update(patch)
        .eq("project_id", project["id"])
        .eq("species_id", species_id)
        .execute()
    )
    return {"status": "updated"}


@router.delete("/{slug}/species/{species_id}")
async def remove_species(slug: str, species_id: str, user: RequireUser) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    (
        client.table("project_species")
        .delete()
        .eq("project_id", project["id"])
        .eq("species_id", species_id)
        .execute()
    )
    return {"status": "removed"}


# ─── targets ───────────────────────────────────────────────────────────

@router.post("/{slug}/targets")
async def create_target(
    slug: str, payload: TargetCreate, user: RequireUser
) -> dict[str, Any]:
    client = service_client()
    project = project_for(slug, user, "edit")
    row = {
        "project_id": project["id"],
        **payload.model_dump(),
        "created_at": _now(),
        "updated_at": _now(),
    }
    result = client.table("targets").insert(row).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="insert_failed")
    return result.data[0]


@router.patch("/{slug}/targets/{target_id}")
async def update_target(
    slug: str,
    target_id: str,
    payload: TargetUpdate,
    user: RequireUser,
) -> dict[str, Any]:
    client = service_client()
    project = project_for(slug, user, "edit")
    patch = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not patch:
        raise HTTPException(status_code=400, detail="empty_patch")
    patch["updated_at"] = _now()

    result = (
        client.table("targets")
        .update(patch)
        .eq("id", target_id)
        .eq("project_id", project["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="target_not_found")
    return result.data[0]


@router.delete("/{slug}/targets/{target_id}")
async def delete_target(
    slug: str, target_id: str, user: RequireUser
) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    (
        client.table("targets")
        .delete()
        .eq("id", target_id)
        .eq("project_id", project["id"])
        .execute()
    )
    return {"status": "deleted"}

# ─── narrative ─────────────────────────────────────────────────────────

@router.get("/{slug}/narrative")
async def get_narrative(slug: str, user: RequireUser) -> dict[str, Any]:
    project = project_for(slug, user, "read", "id, owner_id, narrative")
    return {"narrative": project.get("narrative") or ""}


@router.put("/{slug}/narrative")
async def update_narrative(
    slug: str, payload: NarrativeUpdate, user: RequireUser
) -> dict[str, str]:
    client = service_client()
    existing = project_for(slug, user, "edit", not_found="not_found")
    client.table("projects").update(
        {"narrative": payload.narrative, "updated_at": _now()}
    ).eq("id", existing["id"]).execute()
    return {"status": "saved"}


# ─── workflow steps ────────────────────────────────────────────────────

@router.get("/{slug}/steps")
async def list_steps(slug: str, user: RequireUser) -> list[dict[str, Any]]:
    client = service_client()
    project = project_for(slug, user, "read")

    result = (
        client.table("workflow_steps")
        .select("*")
        .eq("project_id", project["id"])
        .order("sort_order", desc=False)
        .order("created_at", desc=False)
        .execute()
    )
    return result.data or []


@router.post("/{slug}/steps")
async def create_step(
    slug: str, payload: WorkflowStepCreate, user: RequireUser
) -> dict[str, Any]:
    client = service_client()
    project = project_for(slug, user, "edit")
    row = {
        "project_id": project["id"],
        **{k: v for k, v in payload.model_dump().items() if v is not None},
        "created_at": _now(),
        "updated_at": _now(),
    }
    result = client.table("workflow_steps").insert(row).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="insert_failed")
    return result.data[0]


@router.patch("/{slug}/steps/{step_id}")
async def update_step(
    slug: str,
    step_id: str,
    payload: WorkflowStepUpdate,
    user: RequireUser,
) -> dict[str, Any]:
    client = service_client()
    project = project_for(slug, user, "edit")
    patch = {k: v for k, v in payload.model_dump(exclude_unset=True).items()}
    if not patch:
        raise HTTPException(status_code=400, detail="empty_patch")
    patch["updated_at"] = _now()

    result = (
        client.table("workflow_steps")
        .update(patch)
        .eq("id", step_id)
        .eq("project_id", project["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="step_not_found")
    return result.data[0]


@router.delete("/{slug}/steps/{step_id}")
async def delete_step(
    slug: str, step_id: str, user: RequireUser
) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    (
        client.table("workflow_steps")
        .delete()
        .eq("id", step_id)
        .eq("project_id", project["id"])
        .execute()
    )
    return {"status": "deleted"}


@router.post("/{slug}/steps/reorder")
async def reorder_steps(
    slug: str, payload: WorkflowReorder, user: RequireUser
) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    for i, step_id in enumerate(payload.step_ids_in_order):
        client.table("workflow_steps").update(
            {"sort_order": i, "updated_at": _now()}
        ).eq("id", step_id).eq("project_id", project["id"]).execute()

    return {"status": "reordered"}

@router.put("/{slug}/species/{species_id}/structure-refs")
async def update_structure_refs(
    slug: str,
    species_id: str,
    payload: StructureRefsUpdate,
    user: RequireUser,
) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    (
        client.table("project_species")
        .update({"structure_refs": [s.model_dump() for s in payload.structure_refs]})
        .eq("project_id", project["id"])
        .eq("species_id", species_id)
        .execute()
    )
    return {"status": "updated"}

@router.get("/jobs/{job_id}")
async def get_job_status(job_id: str, user: RequireUser) -> dict[str, Any]:
    client = service_client()
    result = (
        client.table("jobs").select("*").eq("id", job_id).maybe_single().execute()
    )
    if not result or not result.data:
        raise HTTPException(status_code=404, detail="job_not_found")
    j = result.data
    if j["owner_id"] != user.id:
        raise HTTPException(status_code=403, detail="not_owner")
    return j
