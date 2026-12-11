# Architecture

Sentinel Bio is three deployable pieces: a SvelteKit front end, a FastAPI back end, and
Supabase (Postgres + auth). Long-running analyses run in separate worker processes that
poll the database — no message broker is required.

```mermaid
flowchart LR
  UI[SvelteKit UI] -- JWT --> API[FastAPI /api]
  API -- service role --> DB[(Supabase Postgres)]
  API -- files --> FS[(project file store)]
  TW[tool worker] -- poll tool_runs --> DB
  JW[job worker] -- poll jobs --> DB
  TW --> TOOLS[[tool modules<br/>MAFFT · IQ-TREE · HyPhy · …]]
  TW -- outputs --> FS
  TW -- result + provenance --> DB
  API -. Methods .-> DB
```

## Request path and permissions

Every project-scoped route begins with one call:

```python
project = project_for(slug, user, "read" | "edit" | "owner")   # app/access.py
```

| level | who | typical use |
|---|---|---|
| `read` | owner, members, anyone if the project is public/unlisted | listing files/runs, downloads, Methods |
| `edit` | owner, editors | uploading, creating/retrying/deleting runs, species, notes |
| `owner` | owner only | rename/delete project, scaffold, membership |

`GET /api/projects/{slug}` returns `my_role` so the UI shows exactly the controls the
API will accept (`canEdit` vs `isOwner` in the front end).

## Tool execution

1. `POST /projects/{slug}/runs` inserts a `tool_runs` row with `status="queued"`.
2. A `ToolRunWorker` (`app/workers/tool_runs.py`) claims it with an optimistic
   `UPDATE … WHERE status='queued'`, so several workers can run safely.
3. It resolves the tool from the registry (`app/tools/registry.py`, auto-discovered),
   collects **provenance**, runs the tool (live log lines streamed to the row),
   stores output files in project storage and registers them in `project_files`.
4. The row ends `done` with `result` (tool output + `provenance`) or `failed` with the
   traceback.

`PollingWorker` (`app/workers/base.py`) is the shared claim/poll/run loop; the admin
`jobs` worker is a second subclass. `JOB_BACKEND=redis` swaps delivery to arq without
changing the job bodies.

## Provenance and Methods

`app/provenance.py` records, per run: versions of each external executable the tool
declares (`ToolDef.executables`, probed with `--version`), versions of the declared
Python packages, SHA-256 of the canonicalised parameters, name + SHA-256 of every
input file, and platform. `app/methods.py` renders these (plus the tool's citations
and any non-default parameters) as Markdown. It reads what was recorded **at run
time**, so the text stays correct after servers are upgraded.

## Extension points

| to add | do this |
|---|---|
| a tool | new module in `backend/app/tools/` calling `register(ToolDef(...))` |
| its result view | `frontend/src/lib/tools/results/MyResult.svelte` + one line in `index.ts` |
| a reference library | a tool that emits site/region lists (see `cancer_hotspots`) |
| an endpoint | the resource's module in `backend/app/routes/` + a function in `frontend/src/lib/api/` |
| a job kind | `app/worker.py` + `app.jobs.JOB_FUNCTIONS` + `ARG_BUILDERS` in `app/workers/jobs.py` |

## Known limitations

- Access control is enforced in application code using the Supabase service-role key;
  Postgres row-level security is not the enforcement layer.
- The initial database schema exists only as `remote.dump`; early migrations are not
  committed as SQL.
- Tool outputs are stored on local disk (`FILES_DIR`), not object storage.
- Provenance records versions but not the NCBI database release/date queried.
