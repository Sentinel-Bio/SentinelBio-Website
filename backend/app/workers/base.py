"""Shared polling loop for Postgres-backed job queues.

Both background workers follow the same shape: poll a table for rows whose
`status` is "queued", atomically claim one (optimistic concurrency on the
UPDATE), run it in an asyncio task, keep at most `max_concurrent` in flight.
Only the table, the claim payload, the concurrency and the "run one row"
behaviour differ — those are the hooks a subclass fills in.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.supabase_client import service_client


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class PollingWorker:
    """Claim-and-run loop over one status-bearing table."""

    #: log prefix, e.g. "tool_worker"
    name: str = "worker"
    #: table holding the queue rows
    table: str = ""
    poll_interval: float = 2.0
    max_concurrent: int = 1

    # ── hooks ───────────────────────────────────────────────────────
    def claim_fields(self) -> dict[str, Any]:
        """Extra columns to set when claiming a row (status/updated_at are implicit)."""
        return {}

    async def run_one(self, job: dict[str, Any]) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    # ── claiming ────────────────────────────────────────────────────
    def claim_job(self) -> dict[str, Any] | None:
        """Atomically claim the oldest queued row, or None if there is none / we lost the race."""
        client = service_client()
        queued = (
            client.table(self.table)
            .select("*")
            .eq("status", "queued")
            .order("created_at", desc=False)
            .limit(1)
            .execute()
        )
        if not queued.data:
            return None
        job = queued.data[0]
        claimed = (
            client.table(self.table)
            .update({"status": "running", "updated_at": now_iso(), **self.claim_fields()})
            .eq("id", job["id"])
            .eq("status", "queued")  # optimistic concurrency check
            .execute()
        )
        return claimed.data[0] if claimed.data else None

    # ── loop ────────────────────────────────────────────────────────
    def _log(self, msg: str) -> None:
        print(f"[{self.name}] {msg}")

    def _reap(self, running: set[asyncio.Task]) -> None:
        for task in list(running):
            if task.done():
                running.discard(task)
                try:
                    task.result()
                except Exception as e:  # defensive — run_one should catch its own
                    self._log(f"task exception escaped: {e}")

    async def run_forever(self) -> None:
        self._log(f"started; poll={self.poll_interval}s, max_concurrent={self.max_concurrent}")
        running: set[asyncio.Task] = set()
        try:
            while True:
                try:
                    self._reap(running)
                    claimed = 0
                    while len(running) < self.max_concurrent:
                        job = self.claim_job()
                        if not job:
                            break
                        running.add(asyncio.create_task(self.run_one(job)))
                        claimed += 1
                    # Nothing claimed → idle for a full poll; else re-check quickly for more.
                    await asyncio.sleep(self.poll_interval if claimed == 0 else 0.1)
                except (KeyboardInterrupt, asyncio.CancelledError):
                    raise
                except Exception as e:
                    self._log(f"loop error: {e}")
                    await asyncio.sleep(self.poll_interval)
        finally:
            if running:
                self._log(f"waiting on {len(running)} running jobs…")
                await asyncio.gather(*running, return_exceptions=True)
            self._log("stopped")

    def main(self) -> None:
        """Process entry point (`python -m app.<worker>`)."""
        try:
            asyncio.run(self.run_forever())
        except KeyboardInterrupt:
            pass
