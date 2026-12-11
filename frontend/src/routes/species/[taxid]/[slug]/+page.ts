import { error } from '@sveltejs/kit';
import { getSpecies } from '$lib/api';
import type { PageLoad } from './$types';
import { PUBLIC_BACKEND_URL } from '$env/static/public';

// Public data, so it can render on the server, but only when the API has an absolute URL
// (a relative `/api` URL cannot be resolved outside the browser).
export const ssr = PUBLIC_BACKEND_URL.startsWith('http');

export const load: PageLoad = async ({ params, fetch }) => {
  const taxid = Number(params.taxid);
  if (!Number.isInteger(taxid) || taxid <= 0) {
    throw error(404, 'invalid taxid');
  }
  try {
    const species = await getSpecies(taxid);
    return { species };
  } catch (e) {
    throw error(404, e instanceof Error ? e.message : 'not found');
  }
};
