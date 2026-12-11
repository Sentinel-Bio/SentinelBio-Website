# Reaching Sentinel Bio from elsewhere (website only)

Goal: open the site from another machine (e.g. a work PC) **without** exposing the rest of
the host. Only the web app is routed; SSH, RDP, databases etc. stay untouched.

```
browser ─▶ tunnel / port-forward ─▶ Caddy 127.0.0.1:8080 ─┬─▶ /api/*   FastAPI    127.0.0.1:8000
                                    (IP allow-list)       └─▶ the rest SvelteKit  127.0.0.1:4173
```

Everything binds to loopback; Caddy (`deploy/Caddyfile`) is the only entrance and returns
403 unless the client IP is in `ALLOWED_IPS`. The app's own sign-in still applies.

## 1. Run the three pieces (each bound to 127.0.0.1)

```bash
# backend/                     (needs backend/.env — see .env.example)
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
uv run python -m app.tool_worker          # separate terminal
# frontend/                    (needs frontend/.env)
pnpm build && pnpm preview                 # serves on 127.0.0.1:4173 (VITE_HOST to override)
# repo root
ALLOWED_IPS="<IPs allowed to browse, space-separated>" caddy run --config deploy/Caddyfile --adapter caddyfile
```

Leave `PUBLIC_BACKEND_URL` empty so the browser calls same-origin `/api` (no CORS needed).

## 2. Pick ONE way in

| Option | Needs | Notes |
|---|---|---|
| **Cloudflare quick tunnel** `cloudflared tunnel --url http://127.0.0.1:8080` | nothing on the router, no account | HTTPS URL `*.trycloudflare.com`, new on every run; traffic passes through Cloudflare. The allow-list uses `CF-Connecting-IP` (trusted only because it arrives from loopback). |
| **Tailscale** | Tailscale on both machines | Private, no public URL; the allow-list is then unnecessary. Often not installable on a work PC. |
| **Router port-forward** 8080 → this host | router access + a public (non-CGNAT) IPv4 | Plain HTTP unless you add a domain + TLS — do not send passwords over it. Exposes your home IP. |

## 3. Supabase must accept the new origin

If the site uses a hosted Supabase project: add the public URL (the tunnel URL) under
*Authentication → URL Configuration* (Site URL / Redirect URLs), otherwise sign-in
redirects fail. Quick-tunnel URLs change each run; a named tunnel on your own domain does not.

## Caveats

- An IP allow-list is coarse: a work network often shares one public IP across many people,
  and the IP can change. Treat it as a first gate, not the only one.
- Never expose the Supabase CLI's local stack publicly: it publishes Postgres (54322) and
  the API (54321) on all interfaces with default credentials. Use it for local development only.
