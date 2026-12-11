"""Create supabase/.env for the LOCAL Supabase stack (`supabase start`).

Why: the Supabase CLI ships a publicly-known default JWT secret and demo keys. Anyone
who knows them can mint a service_role token for a stack that uses them. supabase/config.toml
therefore reads its own secret and keys from supabase/.env (git-ignored), which this script
generates. Secrets are written to the file only - never printed.

Usage (from the repo root):  python3 scripts/mint_local_supabase_keys.py
Refuses to overwrite an existing supabase/.env.
"""
import base64, hashlib, hmac, json, os, secrets, time
def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def jwt(secret, role):
    h = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    p = b64(json.dumps({"iss": "supabase", "role": role, "iat": int(time.time()),
                        "exp": int(time.time()) + 10 * 365 * 86400}, separators=(",", ":")).encode())
    sig = b64(hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest())
    return f"{h}.{p}.{sig}"
if os.path.exists("supabase/.env"):
    raise SystemExit("supabase/.env already exists - not overwriting it")
secret = secrets.token_hex(32)
old = os.umask(0o077)
with open("supabase/.env", "w") as f:
    f.write(f"SUPABASE_AUTH_JWT_SECRET={secret}\nSUPABASE_ANON_KEY={jwt(secret,'anon')}\nSUPABASE_SERVICE_ROLE_KEY={jwt(secret,'service_role')}\n")
os.umask(old)
print("wrote supabase/.env with", 3, "entries")
