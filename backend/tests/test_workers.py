"""PollingWorker claim logic against a tiny in-memory fake of the Supabase client."""
import asyncio

from app.workers import base
from app.workers.base import PollingWorker


class FakeTable:
    def __init__(self, rows):
        self.rows, self._filters, self._update, self._limit = rows, [], None, None

    def select(self, *_):
        return self

    def order(self, *_, **__):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def update(self, payload):
        self._update = payload
        return self

    def execute(self):
        hits = [r for r in self.rows if all(r.get(c) == v for c, v in self._filters)]
        if self._limit:
            hits = hits[: self._limit]
        if self._update is not None:
            for r in hits:
                r.update(self._update)
        class R:  # noqa: N801
            data = hits
        return R()


class FakeClient:
    def __init__(self, rows):
        self.rows = rows

    def table(self, _):
        return FakeTable(self.rows)


class Echo(PollingWorker):
    table = "t"
    max_concurrent = 1

    def __init__(self):
        self.seen = []

    def claim_fields(self):
        return {"progress": 5}

    async def run_one(self, job):
        self.seen.append(job["id"])


def test_claim_marks_running_and_applies_extra_fields(monkeypatch):
    rows = [{"id": 1, "status": "queued"}, {"id": 2, "status": "queued"}]
    monkeypatch.setattr(base, "service_client", lambda: FakeClient(rows))
    job = Echo().claim_job()
    assert job["id"] == 1 and job["status"] == "running" and job["progress"] == 5
    assert rows[1]["status"] == "queued"


def test_claim_returns_none_when_queue_empty(monkeypatch):
    monkeypatch.setattr(base, "service_client", lambda: FakeClient([{"id": 1, "status": "done"}]))
    assert Echo().claim_job() is None


def test_run_forever_drains_queue_then_stops_on_cancel(monkeypatch):
    rows = [{"id": 1, "status": "queued"}, {"id": 2, "status": "queued"}]
    monkeypatch.setattr(base, "service_client", lambda: FakeClient(rows))
    worker = Echo()
    worker.poll_interval = 0.01

    async def scenario():
        task = asyncio.create_task(worker.run_forever())
        await asyncio.sleep(0.3)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())
    assert worker.seen == [1, 2]
