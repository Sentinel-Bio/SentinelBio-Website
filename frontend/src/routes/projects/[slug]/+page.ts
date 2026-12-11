import { error } from '@sveltejs/kit';
import { getProject } from '$lib/api';
import type { PageLoad } from './$types';

// These pages load their data with the signed-in browser session, which the server
// does not have; a server-side load would fail (or hit the API unauthenticated).
export const ssr = false;

export const load: PageLoad = async ({ params }) => {
  try {
    const project = await getProject(params.slug);
    return { project };
  } catch (e) {
    throw error(404, e instanceof Error ? e.message : 'not found');
  }
};
