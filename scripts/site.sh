#!/usr/bin/env bash
# Start / stop the whole Sentinel Bio site on this machine, against the LOCAL Supabase stack.
#
#   scripts/site.sh start     # supabase -> harden DB -> API + workers -> web -> Caddy front door
#   scripts/site.sh stop
#   scripts/site.sh status
#   scripts/site.sh bulk <taxid> [--dry-run]   # fill the tree from NCBI in bulk
#   scripts/site.sh pack [--download]          # build the tree pack (whole tree of life)
#
# No .env files are written: secrets come from supabase/.env (see
# scripts/mint_local_supabase_keys.py) and are passed to each process through its
# environment only. Logs and PIDs live in .run/ (git-ignored).
#
# Overridable: ALLOWED_IPS (space-separated; who may browse), SITE_HOST (LAN IP shown in the
# final hint), NCBI_EMAIL (contact address for NCBI Entrez).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/.run"
mkdir -p "$RUN"
cd "$ROOT"

ALLOWED_IPS="${ALLOWED_IPS:-192.168.15.3 186.249.222.1}"
SITE_HOST="${SITE_HOST:-$(ip -4 route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}')}"
SB_EXCLUDE="studio,imgproxy,logflare,vector,edge-runtime,realtime,postgres-meta,mailpit,supavisor,storage-api"
DB_CONTAINER="supabase_db_$(basename "$ROOT")"

log() { printf '[site] %s\n' "$*"; }

load_secrets() {
  [ -f supabase/.env ] || { echo "supabase/.env missing - run: python3 scripts/mint_local_supabase_keys.py" >&2; exit 1; }
  set -a; . supabase/.env; set +a
}

supabase_up() {
  if curl -fs -o /dev/null "http://127.0.0.1:54321/auth/v1/health" -H "apikey: $SUPABASE_ANON_KEY"; then
    log "supabase already running"
  else
    log "starting supabase (output filtered: the CLI prints keys)"
    supabase start -x "$SB_EXCLUDE" 2>&1 | grep -E "Started|rror|unhealthy|failed" || true
  fi
}

# The CLI publishes Postgres on 0.0.0.0 with a default password. Without root we cannot
# firewall it, so remove the pg_hba rules that admit non-docker source addresses
# (LAN/WAN). Containers (172.16/12) and the host's own docker-proxy still work.
harden_db() {
  docker exec -u root "$DB_CONTAINER" sh -c \
    "sed -i -E '/ (10\\.0\\.0\\.0\\/8|192\\.168\\.0\\.0\\/16|0\\.0\\.0\\.0\\/0|::0\\/0) /d' /etc/postgresql/pg_hba.conf"
  # reload without a password: SIGHUP the postmaster (first line of postmaster.pid)
  docker exec -u root "$DB_CONTAINER" sh -c 'kill -HUP "$(head -1 /var/lib/postgresql/data/postmaster.pid)"'
  sleep 1
  log "pg_hba now admits: $(docker exec "$DB_CONTAINER" grep -vE '^\s*#|^\s*$' /etc/postgresql/pg_hba.conf | awk '{print $4}' | tr '\n' ' ')"
}

spawn() { # name cmd...
  local name="$1"; shift
  if [ -f "$RUN/$name.pid" ] && kill -0 "$(cat "$RUN/$name.pid")" 2>/dev/null; then log "$name already running"; return; fi
  setsid nohup "$@" >"$RUN/$name.log" 2>&1 &
  echo $! >"$RUN/$name.pid"
  log "started $name (pid $!)"
}

start() {
  load_secrets
  supabase_up
  harden_db

  export SUPABASE_URL="http://127.0.0.1:54321" SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY
  export SUPABASE_JWT_SECRET="$SUPABASE_AUTH_JWT_SECRET" JOB_BACKEND=postgres NCBI_EMAIL="${NCBI_EMAIL:-you@example.org}"
  (cd backend
    spawn api uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
    spawn tool_worker uv run python -m app.tool_worker
    spawn job_worker uv run python -m app.job_worker)

  log "building frontend (Supabase is reverse-proxied at /supabase on the site origin)"
  (cd frontend
    PUBLIC_SUPABASE_URL="/supabase" PUBLIC_SUPABASE_ANON_KEY="$SUPABASE_ANON_KEY" PUBLIC_BACKEND_URL= \
      pnpm build >"$RUN/build.log" 2>&1 || { tail -20 "$RUN/build.log"; exit 1; }
    PUBLIC_SUPABASE_INTERNAL_URL="http://127.0.0.1:54321" spawn web pnpm preview --host 127.0.0.1 --port 4173)

  ALLOWED_IPS="$ALLOWED_IPS" ALLOWED_IPS_RE="$(printf '%s' "$ALLOWED_IPS" | sed 's/\./\\./g; s/ /|/g')" spawn caddy caddy run --config deploy/Caddyfile --adapter caddyfile
  sleep 4
  status
  log "open:  http://$SITE_HOST:8080   (allowed: $ALLOWED_IPS)"
  log "or via ssh -L 8081:127.0.0.1:8081 ... then http://localhost:8081"
}

stop() {
  for f in "$RUN"/*.pid; do
    [ -e "$f" ] || continue
    n="$(basename "$f" .pid)"
    kill -- "-$(cat "$f")" 2>/dev/null && log "stopped $n" || true
    rm -f "$f"
  done
  log "supabase left as is (stop it with: supabase stop)"
}

# scripts/site.sh bulk 40674 [--dry-run]   fill the tree from NCBI in bulk (see backend/app/bulk_import.py)
bulk() {
  load_secrets
  export SUPABASE_URL="http://127.0.0.1:54321" SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY
  export SUPABASE_JWT_SECRET="$SUPABASE_AUTH_JWT_SECRET" NCBI_EMAIL="${NCBI_EMAIL:-you@example.org}"
  (cd backend && uv run python -m app.bulk_import "$@")
}

# scripts/site.sh pack [--download]   build the tree pack (whole tree of life) from NCBI's taxonomy dump
pack() {
  load_secrets
  export SUPABASE_URL="http://127.0.0.1:54321" SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY
  export SUPABASE_JWT_SECRET="$SUPABASE_AUTH_JWT_SECRET" NCBI_EMAIL="${NCBI_EMAIL:-you@example.org}"
  (cd backend && uv run python -m app.taxpack.build "$@")
}

status() {
  for n in api tool_worker job_worker web caddy; do
    if [ -f "$RUN/$n.pid" ] && kill -0 "$(cat "$RUN/$n.pid")" 2>/dev/null; then echo "  up    $n"; else echo "  DOWN  $n"; fi
  done
}

case "${1:-}" in
  start) start ;; stop) stop ;; status) status ;;
  bulk) shift; bulk "$@" ;;
  pack) shift; pack "$@" ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
