"""Postgres-polled worker for the `jobs` table (admin / taxon jobs).

Run in its own process when `job_backend="postgres"` (the default):
    uv run python -m app.job_worker

Redis-free counterpart to `app.worker` (the arq worker). It reuses the exact same
job function bodies (via `app.jobs.JOB_FUNCTIONS`) — only delivery differs: instead
of arq pulling a task off Redis, this loop claims a `jobs` row whose status is
"queued" and calls the matching function.

Why separate from the tool-run worker? Different table (`jobs` vs `tool_runs`),
different concurrency (taxon fetches are NCBI-rate-limited, so one at a time), and
different arg-reconstruction (these jobs were designed for arq's positional enqueue,
so positional args are rebuilt from the stored `params`).

The job functions expect an arq-style `ctx` dict first; we pass `{}` since none use
it. They self-manage their status transitions (running → done/failed) and progress.

Adding a job kind: write the function in `app.worker`, add it to
`app.jobs.JOB_FUNCTIONS`, and add its params→args builder to `ARG_BUILDERS` below.
"""
from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any

from app.jobs import JOB_FUNCTIONS
from app.supabase_client import service_client
from app.workers.base import PollingWorker, now_iso

# ─── params → positional args reconstruction ─────────────────────────
#
# In redis mode a route calls e.g. enqueue("fetch_taxon_recursive", job_id,
# root_taxid, stop_rank, max_species). In postgres mode there are no positional
# args on the wire — only the `jobs` row, whose `params` jsonb holds the same
# values by name. These builders turn that row back into the positional tail the
# function expects (everything after `ctx`).


def _args_fetch_taxon_recursive(job: dict[str, Any]) -> list[Any]:
    p = job.get("params") or {}
    return [job["id"], int(p["root_taxid"]), str(p["stop_rank"]), int(p["max_species"])]


def _args_fetch_taxon_bulk(job: dict[str, Any]) -> list[Any]:
    p = job.get("params") or {}
    return [
        job["id"], int(p["root_taxid"]), str(p.get("rank", "species")),
        bool(p.get("exclude_placeholders", True)), int(p.get("max_new", 20000)),
    ]


def _args_resync_species(job: dict[str, Any]) -> list[Any]:
    p = job.get("params") or {}
    return [job["id"], int(p["taxid"])]


def _args_id_only(job: dict[str, Any]) -> list[Any]:
    return [job["id"]]


def _args_run_fastqc_job(job: dict[str, Any]) -> list[Any]:
    p = job.get("params") or {}
    return [job["id"], str(p["fastq_b64"]), str(p["filename"])]


ARG_BUILDERS: dict[str, Callable[[dict[str, Any]], list[Any]]] = {
    "fetch_taxon_recursive": _args_fetch_taxon_recursive,
    "fetch_taxon_bulk": _args_fetch_taxon_bulk,
    "resync_species": _args_resync_species,
    "resync_all_species": _args_id_only,
    "backfill_lineages": _args_id_only,
    "run_fastqc_job": _args_run_fastqc_job,
}


def _mark_failed(job_id: str, error: str) -> None:
    service_client().table("jobs").update({
        "status": "failed",
        "error": error[:5000],
        "finished_at": now_iso(),
        "updated_at": now_iso(),
    }).eq("id", job_id).execute()


class JobWorker(PollingWorker):
    name = "job_worker"
    table = "jobs"
    poll_interval = 2.0
    # Taxon fetches hammer NCBI and are internally rate-limited (1.5s/species). Two
    # at once would double the request rate, so keep this at 1 unless you have an
    # NCBI API key and have raised the per-job pacing accordingly.
    max_concurrent = 1

    def claim_fields(self) -> dict[str, Any]:
        # The job functions also set running + started_at themselves; re-setting is
        # idempotent. This is the claim marker so a second worker can't grab the row.
        return {"started_at": now_iso()}

    async def run_one(self, job: dict[str, Any]) -> None:
        kind = job.get("kind")
        fn = JOB_FUNCTIONS.get(kind)
        builder = ARG_BUILDERS.get(kind)
        if not fn or not builder:
            # Unknown kind — fail it so it doesn't sit "running" forever.
            _mark_failed(job["id"], f"unknown job kind: {kind}")
            return

        self._log(f"start {kind} (job {job['id']})")
        try:
            await fn({}, *builder(job))
            self._log(f"done  {job['id']}")
        except Exception as e:
            # The functions set status=failed themselves before re-raising; this is
            # a safety net so a row isn't left "running" if something escaped.
            self._log(f"FAIL  {job['id']}: {e}")
            try:
                cur = (
                    service_client().table("jobs").select("status")
                    .eq("id", job["id"]).maybe_single().execute()
                )
                if cur and cur.data and cur.data.get("status") == "running":
                    _mark_failed(job["id"], f"{e}\n{traceback.format_exc()}")
            except Exception:
                pass
