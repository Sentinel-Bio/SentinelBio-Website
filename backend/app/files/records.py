"""Persist a blob to project storage and register it in `project_files`.

One implementation of "write bytes → insert row → roll the file back if the insert
fails", shared by the NCBI routes and the tool worker (which previously each had
their own copy).
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.files import store


def save_project_file(
    client,
    *,
    project_id: str,
    owner_id: str,
    subdir: str,
    filename: str,
    content: bytes,
    mime_hint: str,
    source: str,
    source_metadata: dict[str, Any],
    species_id: str | None = None,
    tool_run_id: str | None = None,
) -> dict[str, Any] | None:
    """Write `content` under `<project>/<subdir>/` and insert the `project_files` row.

    Returns the inserted row, or None if the insert failed (in which case the file
    written to disk is removed so no orphan is left behind).
    """
    meta = store.write_bytes(project_id, subdir=subdir, filename=filename, content=content)
    row: dict[str, Any] = {
        "project_id": project_id,
        "owner_id": owner_id,
        "name": meta["name"],
        "storage_path": meta["storage_path"],
        "size": meta["size"],
        "sha256": meta["sha256"],
        "mime_hint": mime_hint,
        "source": source,
        "source_metadata": source_metadata,
        "species_id": species_id,
        "created_at": datetime.now(UTC).isoformat(),
    }
    if tool_run_id is not None:
        row["tool_run_id"] = tool_run_id
    inserted = client.table("project_files").insert(row).execute()
    if not inserted.data:
        try:
            store.delete(project_id, meta["storage_path"])
        except Exception:
            pass
        return None
    return inserted.data[0]
