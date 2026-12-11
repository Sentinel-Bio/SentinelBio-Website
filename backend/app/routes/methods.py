"""Auto-generated Methods section for a project's completed tool runs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.access import project_for
from app.auth import RequireUser
from app.methods import build_methods
from app.supabase_client import service_client
from app.tools.registry import all_tools

router = APIRouter(prefix="/projects", tags=["methods"])


@router.get("/{slug}/methods")
async def get_methods(slug: str, user: RequireUser) -> dict[str, Any]:
    """Markdown Methods text built from the project's finished runs (any reader)."""
    project = project_for(slug, user, "read", "id, owner_id, name")
    runs = (
        service_client()
        .table("tool_runs")
        .select("id, tool, label, status, params, result, created_at, finished_at")
        .eq("project_id", project["id"])
        .eq("status", "done")
        .order("created_at", desc=False)
        .execute()
        .data
        or []
    )
    tools = {t.id: t for t in all_tools()}
    return {"markdown": build_methods(project, runs, tools), "n_runs": len(runs)}
