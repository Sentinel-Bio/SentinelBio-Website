"""Test setup: dummy settings so `app` imports without a real Supabase project."""
import os

for key in (
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_JWT_SECRET",
):
    os.environ.setdefault(key, "test")
