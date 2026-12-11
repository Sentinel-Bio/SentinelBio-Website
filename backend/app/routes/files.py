"""Project file management endpoints."""
from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.access import project_for
from app.auth import RequireUser
from app.files import store
from app.files.detect import detect_category, detect_mime_hint
from app.supabase_client import service_client

router = APIRouter(prefix="/projects", tags=["files"])


def _now() -> str:
    return datetime.now(UTC).isoformat()


# ─── Listing ────────────────────────────────────────────────────────

@router.get("/{slug}/files")
async def list_files(
    slug: str,
    user: RequireUser,
    kind: str | None = None,
    category: str | None = None,
    species_id: str | None = None,
    # Smart filters — match against source_metadata (including inferred values
    # for files that pre-date the structured naming convention).
    gene: str | None = None,
    meta_kind: str | None = None,
    tool: str | None = None,
    species_ids: str | None = None,
    name_substring: str | None = None,
) -> list[dict[str, Any]]:
    from app.tools._naming import enrich_file_metadata

    client = service_client()
    project = project_for(slug, user, "read")
    q = (
        client.table("project_files").select("*")
        .eq("project_id", project["id"])
        .order("created_at", desc=True)
    )
    if kind:
        kinds = [k.strip() for k in kind.split(",") if k.strip()]
        if len(kinds) == 1:
            q = q.eq("mime_hint", kinds[0])
        elif kinds:
            q = q.in_("mime_hint", kinds)
    if species_id:
        q = q.eq("species_id", species_id)
    if species_ids:
        ids = [s.strip() for s in species_ids.split(",") if s.strip()]
        if ids:
            q = q.in_("species_id", ids)
    result = q.execute()

    rows = result.data or []

    # Decorate each row: ensure category is set, and add inferred metadata
    # from the filename for files that don't already have it.
    enriched: list[dict[str, Any]] = []
    for r in rows:
        meta = r.get("source_metadata") or {}
        if not meta.get("category"):
            meta["category"] = detect_category(r["name"], r["mime_hint"], None)
            r["source_metadata"] = meta
        enriched.append(enrich_file_metadata(r))

    # Now apply smart filters against the enriched metadata.
    def _matches(row: dict[str, Any]) -> bool:
        m = row.get("source_metadata") or {}
        if category and m.get("category") != category:
            return False
        if gene:
            g = (m.get("gene") or "").upper()
            if g != gene.upper():
                return False
        if meta_kind:
            k = (m.get("kind") or "").lower()
            if k != meta_kind.lower():
                return False
        if tool:
            t = (m.get("tool") or "").lower()
            if t != tool.lower():
                return False
        if name_substring:
            if name_substring.lower() not in row.get("name", "").lower():
                return False
        return True

    return [r for r in enriched if _matches(r)]


@router.get("/{slug}/files/facets")
async def file_facets(
    slug: str,
    user: RequireUser,
) -> dict[str, Any]:
    """Return distinct filter values present in the project's files.

    Used by the smart file picker to populate filter dropdowns. Includes
    inferred metadata (so old files contribute too)."""
    from app.tools._naming import enrich_file_metadata

    client = service_client()
    project = project_for(slug, user, "read")
    result = (
        client.table("project_files")
        .select("name, source_metadata, species_id, mime_hint")
        .eq("project_id", project["id"])
        .execute()
    )
    rows = result.data or []

    genes: set[str] = set()
    kinds: set[str] = set()
    tools: set[str] = set()
    species_ids: set[str] = set()
    categories: set[str] = set()

    for r in rows:
        enriched = enrich_file_metadata(r)
        m = enriched.get("source_metadata") or {}
        if g := m.get("gene"):
            genes.add(g)
        if k := m.get("kind"):
            kinds.add(k)
        if t := m.get("tool"):
            tools.add(t)
        if c := m.get("category"):
            categories.add(c)
        if sid := r.get("species_id"):
            species_ids.add(sid)

    # Resolve species_ids to readable info (name + short code)
    species_info: list[dict[str, Any]] = []
    if species_ids:
        sres = (
            client.table("species")
            .select("id, scientific_name, common_name")
            .in_("id", list(species_ids))
            .execute()
        )
        from app.tools._naming import species_short_code
        for s in (sres.data or []):
            species_info.append({
                "id": s["id"],
                "name": s["scientific_name"],
                "common": s.get("common_name"),
                "code": species_short_code(s["scientific_name"]),
            })

    return {
        "genes": sorted(genes),
        "kinds": sorted(kinds),
        "tools": sorted(tools),
        "categories": sorted(categories),
        "species": sorted(species_info, key=lambda x: x.get("code") or ""),
        "n_files": len(rows),
    }


# ─── Upload ─────────────────────────────────────────────────────────

@router.post("/{slug}/files")
async def upload_file(
    slug: str,
    user: RequireUser,
    file: UploadFile = File(...),
    species_id: str | None = Form(None),
) -> dict[str, Any]:
    client = service_client()
    project = project_for(slug, user, "edit")
    meta = await store.write_upload(
        project["id"], file, subdir="uploads",
        filename=file.filename or "upload",
        return_head=8192,
    )
    sample = meta.pop("head_bytes", None)
    mime_hint = detect_mime_hint(meta["name"], sample)
    category = detect_category(meta["name"], mime_hint, sample)

    row = {
        "project_id": project["id"],
        "owner_id": user.id,
        "name": meta["name"],
        "storage_path": meta["storage_path"],
        "size": meta["size"],
        "sha256": meta["sha256"],
        "mime_hint": mime_hint,
        "source": "upload",
        "source_metadata": {"category": category},
        "species_id": species_id,
        "created_at": _now(),
    }
    result = client.table("project_files").insert(row).execute()
    if not result.data:
        # Roll back the file write — orphaned file otherwise.
        try:
            store.delete(project["id"], meta["storage_path"])
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="insert_failed")
    return result.data[0]


# ─── Download (stream) ─────────────────────────────────────────────

@router.get("/{slug}/files/{file_id}/download")
async def download_file(slug: str, file_id: str, user: RequireUser) -> FileResponse:
    client = service_client()
    project = project_for(slug, user, "read")
    f = (
        client.table("project_files").select("*")
        .eq("id", file_id).eq("project_id", project["id"])
        .maybe_single().execute()
    )
    if not f or not f.data:
        raise HTTPException(status_code=404, detail="file_not_found")

    try:
        path = store.absolute_path(project["id"], f.data["storage_path"])
    except FileNotFoundError:
        raise HTTPException(status_code=410, detail="file_missing_on_disk") from None

    return FileResponse(
        path=str(path),
        filename=f.data["name"],
        media_type="application/octet-stream",
    )


# ─── Bulk download as archive ────────────────────────────────────

@router.post("/{slug}/files/bulk-download")
async def bulk_download_files(
    slug: str,
    payload: dict[str, Any],
    user: RequireUser,
):
    """Stream a zip or tar.gz archive containing the requested files.

    payload: {file_ids: [...], format: 'zip' | 'tar.gz'}
    Filenames in the archive are the display names (post-rename). Collisions
    are deduplicated by appending '_2', '_3', etc.
    """
    from fastapi.responses import StreamingResponse

    file_ids = payload.get("file_ids") or []
    archive_format = (payload.get("format") or "zip").lower()
    if not file_ids:
        raise HTTPException(status_code=400, detail="no_file_ids")
    if archive_format not in ("zip", "tar.gz", "tar"):
        raise HTTPException(status_code=400, detail="invalid_format")

    client = service_client()
    project = project_for(slug, user, "read")
    # Fetch all requested files; constrain to this project for safety.
    rows_res = (
        client.table("project_files").select("*")
        .eq("project_id", project["id"])
        .in_("id", file_ids)
        .execute()
    )
    rows = rows_res.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="no_files_found")

    # Resolve absolute paths + dedupe display names.
    seen_names: dict[str, int] = {}
    entries: list[tuple[str, str]] = []   # (arcname, abs_path)
    for r in rows:
        try:
            abs_path = str(store.absolute_path(project["id"], r["storage_path"]))
        except FileNotFoundError:
            continue
        if not os.path.exists(abs_path):
            continue

        base = r["name"]
        if base in seen_names:
            seen_names[base] += 1
            stem, _, ext = base.rpartition(".")
            if stem:
                arc = f"{stem}_{seen_names[base]}.{ext}"
            else:
                arc = f"{base}_{seen_names[base]}"
        else:
            seen_names[base] = 1
            arc = base
        entries.append((arc, abs_path))

    if not entries:
        raise HTTPException(status_code=410, detail="all_files_missing_on_disk")

    project_slug = slug
    archive_name = f"{project_slug}_files.{archive_format}"

    if archive_format == "zip":
        import io
        import zipfile

        def zip_stream():
            # Stream chunks via a BytesIO buffer that we drain after each entry.
            buf = io.BytesIO()
            zf = zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED)
            try:
                for arcname, abs_path in entries:
                    zf.write(abs_path, arcname=arcname)
                    # Drain buffer to keep memory bounded for the next entry.
                    chunk = buf.getvalue()
                    if chunk:
                        yield chunk
                        buf.seek(0)
                        buf.truncate(0)
            finally:
                zf.close()
            final = buf.getvalue()
            if final:
                yield final

        return StreamingResponse(
            zip_stream(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{archive_name}"'},
        )
    else:
        # tar.gz (or tar)
        import io
        import tarfile

        mode = "w|gz" if archive_format == "tar.gz" else "w|"

        def tar_stream():
            buf = io.BytesIO()
            tf = tarfile.open(fileobj=buf, mode=mode)
            try:
                for arcname, abs_path in entries:
                    tf.add(abs_path, arcname=arcname, recursive=False)
                    chunk = buf.getvalue()
                    if chunk:
                        yield chunk
                        buf.seek(0)
                        buf.truncate(0)
            finally:
                tf.close()
            final = buf.getvalue()
            if final:
                yield final

        return StreamingResponse(
            tar_stream(),
            media_type="application/gzip" if archive_format == "tar.gz" else "application/x-tar",
            headers={"Content-Disposition": f'attachment; filename="{archive_name}"'},
        )


# ─── Inline text (for tools, viewers) ─────────────────────────────

@router.get("/{slug}/files/{file_id}/text")
async def get_file_text(slug: str, file_id: str, user: RequireUser) -> dict[str, Any]:
    """Return file content as text. Capped at 100MB."""
    client = service_client()
    project = project_for(slug, user, "read")
    f = (
        client.table("project_files").select("*")
        .eq("id", file_id).eq("project_id", project["id"])
        .maybe_single().execute()
    )
    if not f or not f.data:
        raise HTTPException(status_code=404, detail="file_not_found")

    try:
        text = store.read_text(project["id"], f.data["storage_path"])
    except FileNotFoundError:
        raise HTTPException(status_code=410, detail="file_missing_on_disk") from None
    except ValueError as e:
        raise HTTPException(status_code=413, detail=str(e)) from e

    return {
        "id": f.data["id"],
        "name": f.data["name"],
        "size": f.data["size"],
        "mime_hint": f.data["mime_hint"],
        "text": text,
    }


# ─── Delete ────────────────────────────────────────────────────────

@router.patch("/{slug}/files/{file_id}")
async def rename_file(
    slug: str,
    file_id: str,
    payload: dict[str, Any],
    user: RequireUser,
) -> dict[str, Any]:
    """Rename a project file — updates both the DB name AND the on-disk filename.

    The storage path is updated so everything stays in sync. Tool references
    by file ID continue to work transparently."""
    new_name = (payload.get("name") or "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="name_required")
    if len(new_name) > 200:
        raise HTTPException(status_code=400, detail="name_too_long")

    # Sanitize filename: only alphanumerics, dots, underscores, hyphens
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", new_name)
    if not sanitized:
        raise HTTPException(status_code=400, detail="invalid_filename")

    client = service_client()
    project = project_for(slug, user, "edit")
    file_row = (
        client.table("project_files")
        .select("*")
        .eq("id", file_id)
        .eq("project_id", project["id"])
        .maybe_single().execute()
    )
    if not file_row or not file_row.data:
        raise HTTPException(status_code=404, detail="file_not_found")

    old_path = file_row.data["storage_path"]
    old_name = file_row.data["name"]

    # If the name hasn't actually changed, save the I/O
    if sanitized == old_name:
        return file_row.data

    # Construct new storage path: keep directory, swap filename
    new_path = str(Path(old_path).parent / sanitized)

    if not store.exists(project["id"], old_path):
        # File row points to a path that no longer exists on disk. This
        # happens for old uploads that pre-date directory namespacing, or
        # if files were manually moved/deleted. Update DB-only — the
        # storage_path stays stale but the display name updates so tools
        # referencing this file by ID continue working.
        update_result = (
            client.table("project_files")
            .update({"name": sanitized})
            .eq("id", file_id)
            .execute()
        )
        if not update_result.data:
            raise HTTPException(status_code=500, detail="db_rename_failed")
        r = update_result.data[0]
        r["_warning"] = (
            "renamed in DB only; file is missing on disk and could not "
            "be moved"
        )
        return r

    try:
        store.rename(project["id"], old_path, new_path)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"rename_failed: {e!s}") from e

    result = (
        client.table("project_files")
        .update({"name": sanitized, "storage_path": new_path})
        .eq("id", file_id)
        .execute()
    )
    if not result.data:
        # DB update failed; try to roll the filesystem rename back (best effort).
        try:
            store.rename(project["id"], new_path, old_path)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail="db_rename_failed")

    return result.data[0]


@router.delete("/{slug}/files/{file_id}")
async def delete_file(slug: str, file_id: str, user: RequireUser) -> dict[str, str]:
    client = service_client()
    project = project_for(slug, user, "edit")
    f = (
        client.table("project_files").select("*")
        .eq("id", file_id).eq("project_id", project["id"])
        .maybe_single().execute()
    )
    if not f or not f.data:
        raise HTTPException(status_code=404, detail="file_not_found")

    try:
        store.delete(project["id"], f.data["storage_path"])
    except Exception:
        pass  # File missing on disk — still delete the row
    client.table("project_files").delete().eq("id", file_id).execute()
    return {"status": "deleted"}
