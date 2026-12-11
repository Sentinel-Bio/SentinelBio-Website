"""Entry point: `uv run python -m app.job_worker` (implementation in app.workers.jobs)."""
from app.workers.jobs import JobWorker

if __name__ == "__main__":
    JobWorker().main()
