"""Postgres-polled worker for `tool_runs`. No Redis required.

Run in its own process:
    uv run python -m app.tool_worker

Concurrency model:
- Loop polls every `poll_interval` seconds for queued runs.
- Up to `max_concurrent` runs execute in parallel, each in its own asyncio task.
- Tools that do heavy CPU/IO work must wrap it in `asyncio.to_thread` internally
  so they don't block the event loop (MAFFT, IQ-TREE, etc. already do).

Memory safety: max_concurrent defaults to 2 for a 16 GB workstation. Bump it on
a beefier machine, but keep in mind that MAFFT/IQ-TREE on gene-scale input use
~50-200 MB each, while a 2 GB genome fetch streams to disk (constant ~10 MB).
"""
from __future__ import annotations

import asyncio
import traceback
from typing import Any

from app.files.detect import mime_hint_for_output_kind
from app.files.records import save_project_file
from app.job_log import JobLogger
from app.provenance import collect as collect_provenance
from app.provenance import describe_input_files
from app.supabase_client import service_client
from app.tools.registry import get_tool
from app.workers.base import PollingWorker, now_iso


def _persist_outputs(job: dict[str, Any], output_files: list[dict[str, Any]]) -> list[str]:
    """Write each tool output to project storage and register a `project_files` row.

    Returns the new file ids (order preserved, skipped/failed outputs omitted).
    """
    client = service_client()
    run_id = job["id"]
    default_species_id = (job.get("inputs") or {}).get("species_id")
    saved: list[str] = []

    for f in output_files:
        content = f.get("content")
        if not content:
            continue
        kind = f.get("kind", "other")
        # Per-file overrides — tools producing outputs for multiple species tag each
        # file with its own species_id and richer source_metadata.
        metadata = {
            "tool": job["tool"], "run_id": run_id, "kind": kind,
            **(f.get("source_metadata") or {}),
        }
        row = save_project_file(
            client,
            project_id=job["project_id"],
            owner_id=job["owner_id"],
            subdir=f"tools/{run_id}",
            filename=f.get("name", "output"),
            content=content.encode("utf-8") if isinstance(content, str) else content,
            mime_hint=mime_hint_for_output_kind(kind),
            source="tool",
            source_metadata=metadata,
            species_id=f.get("species_id", default_species_id),
            tool_run_id=run_id,
        )
        if row:
            saved.append(row["id"])
    return saved


def _finish_job(job: dict[str, Any], result: dict[str, Any]) -> None:
    """Persist tool outputs, then mark the run done."""
    output_files = result.pop("output_files", []) or []
    result["output_file_ids"] = _persist_outputs(job, output_files) if output_files else []

    service_client().table("tool_runs").update({
        "status": "done",
        "progress": 100,
        "result": result,
        "finished_at": now_iso(),
        "updated_at": now_iso(),
    }).eq("id", job["id"]).execute()


def _fail_job(job: dict[str, Any], error: str) -> None:
    service_client().table("tool_runs").update({
        "status": "failed",
        "error": error[:5000],  # truncate huge tracebacks
        "finished_at": now_iso(),
        "updated_at": now_iso(),
    }).eq("id", job["id"]).execute()


class ToolRunWorker(PollingWorker):
    name = "tool_worker"
    table = "tool_runs"
    poll_interval = 2.0
    max_concurrent = 2

    def claim_fields(self) -> dict[str, Any]:
        return {
            "started_at": now_iso(),
            "progress": 5,
            "logs": "",   # fresh console for this run (matters on retry/re-run)
            "error": None,
        }

    @staticmethod
    def _provenance(tool, inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        """Versions + checksums for the run; never allowed to fail the run itself."""
        try:
            files = describe_input_files(service_client(), list(inputs.get("file_ids") or []))
            return collect_provenance(tool, params, files)
        except Exception as e:  # provenance is best-effort
            return {"schema": 1, "error": f"provenance collection failed: {e}"}

    async def run_one(self, job: dict[str, Any]) -> None:
        tool = get_tool(job["tool"])
        if not tool:
            _fail_job(job, f"unknown tool: {job['tool']}")
            return

        logger = JobLogger(job["id"])
        logger.log(f"=== {job['tool']} starting (run {job['id']}) ===")
        self._log(f"start {job['tool']} (run {job['id']})")
        try:
            # Backward-compatible log injection: only tools whose run() declares
            # a `log` keyword receive it.
            kwargs = {"log": logger} if tool.accepts_log else {}
            inputs, params = job.get("inputs") or {}, job.get("params") or {}
            provenance = await asyncio.to_thread(self._provenance, tool, inputs, params)
            result = await tool.run(inputs, params, job["project_id"], **kwargs)
            result["provenance"] = provenance
            logger.log("tool finished; saving outputs")
            _finish_job(job, result)
            logger.log("=== done ===")
            logger.close()
            self._log(f"done  {job['id']}")
        except Exception as e:
            tb = traceback.format_exc()
            logger.log(f"!!! FAILED: {e}")
            logger.log(tb)
            logger.close()
            _fail_job(job, f"{e}\n{tb}")
            self._log(f"FAIL  {job['id']}: {e}")
