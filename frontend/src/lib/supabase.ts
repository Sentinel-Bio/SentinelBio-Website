import { createBrowserClient, createServerClient } from '@supabase/ssr';
import { PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY } from '$env/static/public';
import { env as publicEnv } from '$env/dynamic/public';

/**
 * PUBLIC_SUPABASE_URL is normally an absolute URL (hosted Supabase). It may instead be a
 * path such as "/supabase" when a reverse proxy (deploy/Caddyfile) exposes Supabase on the
 * same origin as the site — then the very same build works from the LAN, a tunnel or an
 * SSH port-forward, because the browser resolves it against whatever origin it loaded.
 */
const SAME_ORIGIN = PUBLIC_SUPABASE_URL.startsWith('/');

/** Server-side code cannot resolve a relative URL, so it talks to Supabase directly. */
const serverUrl = () =>
  SAME_ORIGIN
    ? (publicEnv.PUBLIC_SUPABASE_INTERNAL_URL ?? 'http://127.0.0.1:54321')
    : PUBLIC_SUPABASE_URL;

const browserUrl = () =>
  typeof window === 'undefined'
    ? serverUrl()
    : new URL(PUBLIC_SUPABASE_URL, window.location.origin).href.replace(/\/$/, '');

// The auth cookie name is derived from the URL's host by default. Browser and server see
// different URLs in same-origin mode, so pin one name or SSR would not see the session.
const cookieOptions = SAME_ORIGIN ? { name: 'sb-sentinel-auth' } : undefined;

export const supabaseBrowser = () =>
  createBrowserClient(browserUrl(), PUBLIC_SUPABASE_ANON_KEY, { cookieOptions });

export const supabaseServer = (cookies: {
  getAll: () => { name: string; value: string }[];
  setAll: (c: { name: string; value: string; options: Record<string, unknown> }[]) => void;
}) => createServerClient(serverUrl(), PUBLIC_SUPABASE_ANON_KEY, { cookies, cookieOptions });
