# Sentinel Bio

A collaborative, self-hostable workspace for comparative and evolutionary
genomics. Organise species and genes of interest into projects, run
bioinformatics tools (retrieval, annotation, alignment, phylogeny, selection,
structure) on the server, and get results that are provenance-tracked and
exportable as a Methods section.

It is **domain-agnostic**: nothing in the platform assumes a particular taxon or
disease. It was first used for a comparative cancer-genetics study in marine
mammals (the creator's undergraduate thesis); that case study ships as an example
reference library (`cancer_hotspots`), not as a built-in assumption.

Built with SvelteKit + FastAPI + Supabase. See [SETUP.md](SETUP.md) to install,
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together and
[docs/paper/](docs/paper/) for the manuscript draft.

## What makes it more than a pipeline

- **Provenance by default** — every run records tool/binary versions, parameter and
  input checksums and platform; `GET /api/projects/{slug}/methods` (the **Methods**
  button) turns that into a citable Methods section.
- **Project-scoped collaboration** — owner / editor / viewer roles enforced in one
  place (`app/access.py`), surfaced to the UI as `my_role`.
- **Extensible by dropping in a file** — a tool is one Python module (auto-discovered);
  its result view is one Svelte component and one registry line.
- **Validated** — `backend/tests/benchmarks/` holds known-answer tests whose expected
  values are derived by hand.

## Layout

```
backend/    FastAPI service (Python 3.12, uv)
  app/
    main.py         app factory; mounts every router under /api
    config.py       all settings (env / .env) — the only place that reads the environment
    auth.py         Supabase JWT verification, RequireUser / RequireAdmin dependencies
    access.py       project permissions: project_for(slug, user, "read"|"edit"|"owner")
    routes/         HTTP layer, one module per resource
    sources/        clients for external data (NCBI, RCSB, iNaturalist, Wikipedia…)
    files/          project file storage, type detection, `save_project_file`
    tools/          bioinformatics tools — one module each, auto-discovered
    workers/        background workers (polling base class + tool-run / job workers)
    provenance.py   software versions + checksums recorded with every run
    methods.py      Methods-section generator (pure function over recorded runs)
  tests/            pytest suite (no Supabase needed)
    benchmarks/     known-answer validation tests
frontend/   SvelteKit app
  src/lib/api/      typed API client, split by domain (`$lib/api` re-exports all)
  src/lib/tools/    tool-run UI: new-run form, result modal + per-tool result renderers, Methods dialog
supabase/   DB migrations and local dev config
```

## Run

```bash
# backend (three processes)
cd backend
uv sync && cp .env.example .env     # then fill in .env
uv run fastapi dev app/main.py      # API on :8000
uv run python -m app.tool_worker    # runs tool_runs (MAFFT, IQ-TREE, BLAST, …)
uv run python -m app.job_worker     # runs admin/taxon jobs (JOB_BACKEND=postgres, default)

# frontend
cd frontend
pnpm install && cp .env.example .env
pnpm dev                            # http://localhost:5173
```

## Test

```bash
cd backend && uv run pytest         # backend (add tests/benchmarks to see validation only)
cd frontend && pnpm check           # svelte-check / TypeScript
```

## Extending

**Add a bioinformatics tool**

1. Create `backend/app/tools/my_tool.py` that calls `register(ToolDef(...))`
   (copy `mafft.py` — it is the smallest complete example). It is discovered
   automatically; there is no import list to edit.
2. Declare an `async def run(inputs, params, project_id, log=None)`; use `log(...)`
   for live console output and return `{"output_files": [...], ...}` to have files
   saved to the project. Set `category`, `executables` (external programs, so their
   versions are recorded) and `citations` on the `ToolDef` — they feed the picker,
   provenance and the Methods section.
3. *(optional)* Show a custom result view: add `MyToolResult.svelte` in
   `frontend/src/lib/tools/results/` and one line in `results/index.ts`. Without it
   the run's result is shown as JSON.
4. *(optional)* Put the tool at a specific spot in the picker via `DISPLAY_ORDER`
   in `tools/registry.py`; unlisted tools are appended.

**Add an API endpoint** — add it to the module in `backend/app/routes/` for that
resource and start with `project = project_for(slug, user, "edit")` for anything
project-scoped. Add the matching function to the right file in
`frontend/src/lib/api/`.

**Add a background job kind** — write it in `app/worker.py`, register it in
`app/jobs.JOB_FUNCTIONS`, and add its params→args builder in
`app/workers/jobs.py` (`ARG_BUILDERS`).
