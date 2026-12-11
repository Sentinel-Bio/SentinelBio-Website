/**
 * HTTP plumbing shared by every API module.
 *
 * - `api()` — JSON in/out, attaches the Supabase token when logged in.
 * - `authedFetch()` — raw `Response` for uploads/downloads; requires a session.
 * - `uploadForm()` — multipart POST returning parsed JSON.
 * - `saveBlob()` — trigger a browser "save as" for a Blob.
 *
 * Domain modules (projects.ts, files.ts, …) only describe endpoints; they should
 * not touch `fetch`, tokens or `PUBLIC_BACKEND_URL` directly.
 */
import { PUBLIC_BACKEND_URL } from '$env/static/public';
import { supabaseBrowser } from '../supabase';

async function accessToken(): Promise<string | null> {
  const { data: { session } } = await supabaseBrowser().auth.getSession();
  return session?.access_token ?? null;
}

/** `"404: {...}"` — the error shape the UI already expects. */
async function httpError(response: Response): Promise<Error> {
  let body: unknown = null;
  try { body = await response.json(); } catch { /* ignore */ }
  return new Error(`${response.status}: ${JSON.stringify(body) || response.statusText}`);
}

/**
 * Fetch wrapper that attaches the Supabase access token if the user is logged in.
 * Throws on non-2xx with the server's error body.
 */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await accessToken();

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init.headers as Record<string, string> | undefined)
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const response = await fetch(`${PUBLIC_BACKEND_URL}${path}`, {
    ...init,
    headers
  });

  if (!response.ok) throw await httpError(response);
  return response.json();
}

/**
 * Authenticated raw fetch (no JSON content-type, no status check) for binary
 * downloads and multipart uploads. Throws `not authenticated` without a session.
 */
export async function authedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const token = await accessToken();
  if (!token) throw new Error('not authenticated');
  return fetch(`${PUBLIC_BACKEND_URL}${path}`, {
    ...init,
    headers: { ...(init.headers as Record<string, string> | undefined), Authorization: `Bearer ${token}` }
  });
}

/** POST a multipart form and parse the JSON response. */
export async function uploadForm<T>(path: string, form: FormData): Promise<T> {
  const r = await authedFetch(path, { method: 'POST', body: form });
  if (!r.ok) throw await httpError(r);
  return r.json();
}

/** Hand a Blob to the browser as a file download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  // Slight delay before revoking so the download has time to start.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
