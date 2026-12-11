"""Entry point: `uv run python -m app.tool_worker` (implementation in app.workers.tool_runs)."""
from app.workers.tool_runs import ToolRunWorker

if __name__ == "__main__":
    ToolRunWorker().main()
