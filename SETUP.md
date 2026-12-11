# Sentinel Bio — setup guide

Self-hosting or local dev for the Sentinel Bio research workspace.

## Prerequisites

- Linux (tested on Arch) or macOS. Works on Windows using WSL.
- Python 3.12+ (installed via [`uv`](https://docs.astral.sh/uv/))
- Node.js 20+ (for the SvelteKit frontend)
- A Supabase project (free tier is fine)
- *(optional)* A Redis instance — only if you set `JOB_BACKEND=redis`

## System-level dependencies

Bioinformatics tools used by backend jobs. Some are needed only for specific
phases of the platform.

### Arch Linux

```bash
sudo pacman -S mafft iqtree
```

### Ubuntu / Debian

```bash
sudo apt install mafft iqtree
```

### macOS (Homebrew)

```bash
brew install mafft iqtree
```

## Backend

```bash
cd backend
uv sync
cp .env.example .env
# Edit .env: Supabase URL, anon key, service key, JWT secret and your NCBI email.
# Every setting is documented in .env.example.
```

### Database migrations

The full schema is in `supabase/migrations/` (the baseline `20260520000000_baseline.sql` was
reconstructed from `remote.dump`, a `pg_dump` of the hosted project from 2026-05-20). Run
the files in filename order in the Supabase SQL editor, or with `supabase db push` for a
linked project. A fresh project then matches the original.

#### Optional: a local Supabase for development

```bash
python3 scripts/mint_local_supabase_keys.py     # writes supabase/.env (git-ignored) with its OWN keys
supabase start -x studio,imgproxy,logflare,vector,edge-runtime,realtime,postgres-meta,mailpit,supavisor,storage-api
```

Use the printed URL and **your** keys from `supabase/.env` (not the demo keys the CLI may
print) in `backend/.env` and `frontend/.env`. Notes: the storage service is excluded (only the
admin species-image upload uses it); and the CLI publishes Postgres/API on all interfaces with
default credentials, so use it on a trusted network only and `supabase stop` when done.
Optional seed: `pg_restore --data-only -n public -t species -d <DB URL> remote.dump`.

### First admin user

After signing in via the frontend, promote your own user to admin:

```sql
update public.profiles set role = 'admin' where email = 'your-email@example.com';
```

### Run backend + workers

Three terminals:

```bash
# Terminal 1 — API
uv run fastapi dev app/main.py
```

```bash
# Terminal 2 — tool runs (MAFFT, IQ-TREE, BLAST, …)
uv run python -m app.tool_worker
```

```bash
# Terminal 3 — admin/taxon jobs (default JOB_BACKEND=postgres)
uv run python -m app.job_worker
# With JOB_BACKEND=redis use the arq worker instead:
#   uv run arq app.worker.WorkerSettings
```

### Tests

```bash
uv run pytest
```

## Frontend

```bash
cd frontend
pnpm install
cp .env.example .env
# Edit .env with your Supabase URL and anon key (PUBLIC_BACKEND_URL can stay
# empty in dev — the Vite server proxies /api to the backend)
pnpm dev
```

Visit http://localhost:5173.

## Troubleshooting

### `mafft: command not found`

System-level dep missing. See the platform-specific install above.

### Tree of life renders blank on home page

Usually means no species are fetched yet. Use `/admin/fetch` to fetch a taxon
(start with `1` for root cellular organisms, stop_rank=`superkingdom` to get
the three domains).

## Filling the tree of life

The tree is drawn from the `species` table. To add a whole group at once (e.g. all mammals):

```bash
scripts/site.sh bulk 40674 --dry-run   # Mammalia: how many are missing, estimated size, free disk
scripts/site.sh bulk 40674             # add them (about a minute for ~7,000 species)
```

(or queue the same work from the admin API: `POST /api/admin/fetch-taxon-bulk`). It uses NCBI's
bulk POST endpoints (one search + 500 taxa per request), writes in 500-row bulk POSTs that never
overwrite existing rows, and skips placeholder names such as "Canis sp. 12" (`--include-placeholders`
keeps them). Only names and lineage are stored, about 1.5 KB per species; descriptions come from
Wikipedia on demand and images are linked, never downloaded, so a mammal-sized import adds roughly
10 MB. A disk guard refuses jobs that would push free space below `--floor-gb` (default 100)
and caps what one run may use (`--budget-mb`, default 300). Run the same module against any
Supabase by pointing `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` at it.

## Themes

Classic (light/dark) and the experimental **Botanical** theme (green, leaf-vein and wood ornaments,
day and night). Switch with the leaf button in the header; the choice is remembered per browser.

### Where the local database lives

The local Supabase database is stored in `data/supabase-db/` inside this repository (git-ignored,
on the same disk as the project), not in Docker's default location. The Docker volume
`supabase_db_SentinelBio-Website` is a bind volume pointing there, created with:

```bash
docker volume create --driver local --opt type=none --opt o=bind \
  --opt device="$PWD/data/supabase-db" \
  --label com.supabase.cli.project=SentinelBio-Website supabase_db_SentinelBio-Website
```

Do this *before* the first `supabase start` on a fresh checkout to keep the data in the project folder.
Never run `supabase stop --no-backup` (it deletes the volume). The files inside are owned by the
database's internal user, so they cannot be browsed or deleted as a normal user (use `docker`, or
`supabase stop` first and remove them with a container).

### The whole tree of life (the "tree pack")

The home page draws every species NCBI knows by name (about 816,000, bacteria and archaea included)
without sending the browser more than it can show. NCBI's complete taxonomy is one 156 MB file;
`scripts/site.sh pack --download` fetches it into `backend/data/taxdump/` and builds the pack into
`backend/data/treepack/<version>/` in about 25 seconds (about 100 MB, of which 88 MB is the
name-search index the server reads; the browser downloads about 0.1 MB to start).

- **Skeleton + tiles.** The page loads a small skeleton (the top of the tree) and fetches a group's
  tile only when that group is big enough on screen. Tiles are precompressed and cached forever.
- **Two-domain tree.** By default Eukaryota is placed inside Archaea as the sister of the Heimdallarchaeota
  (the "eocyte" tree), joined by a node marked as a hypothesis, not an NCBI taxon. `--three-domains` keeps
  NCBI's split. Catch-all folders ("unclassified ...", "environmental samples") and placeholder names
  ("Canis sp. 12", "... bacterium") are left out.
- **Going in.** The first view shows only the top groups; clicking a big group re-draws the tree with
  it at the centre (breadcrumb at the top to go back up), smaller groups are just zoomed to, so any
  species is reachable. Search jumps to any species or group.
- Served by `/api/tree/pack/*` and `/api/tree/search`. Without a pack the page falls back to the small
  tree built from the database. Old pack versions can be deleted by hand; only `latest.json`'s is used.

