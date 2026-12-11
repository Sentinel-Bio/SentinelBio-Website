/** Admin endpoints and background jobs. */
import { api, uploadForm } from './client';
import { toQuery, type Species, type SpeciesFilters } from './species';

export interface Job {
  id: string;
  kind: string;
  status: 'queued' | 'running' | 'done' | 'failed';
  owner_id: string;
  params: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  progress: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at?: string;
}

export async function checkAdmin(): Promise<boolean> {
  try {
    await api('/api/admin/me');
    return true;
  } catch {
    return false;
  }
}

export async function adminListSpecies(filters: SpeciesFilters = {}): Promise<Species[]> {
  return api<Species[]>(`/api/admin/species${toQuery(filters)}`);
}

export async function adminPatchSpecies(
  id: string,
  patch: Partial<{
    scientific_name: string;
    common_name: string | null;
    rank: string | null;
    taxonomy: Record<string, string>;
    data: Record<string, unknown>;
    image: Record<string, unknown> | null;
    needs_review: boolean;
  }>
): Promise<Species> {
  return api(`/api/admin/species/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch)
  });
}

export async function adminDeleteSpecies(id: string): Promise<void> {
  await api(`/api/admin/species/${id}`, { method: 'DELETE' });
}

export async function adminResyncSpecies(id: string): Promise<Job> {
  return api(`/api/admin/species/${id}/resync`, { method: 'POST' });
}

export async function adminFetchTaxon(input: {
  root_taxid: number;
  stop_rank: string;
  max_species?: number;
}): Promise<Job> {
  return api('/api/admin/fetch-taxon', {
    method: 'POST',
    body: JSON.stringify(input)
  });
}

export async function adminListJobs(limit = 200): Promise<Job[]> {
  return api<Job[]>(`/api/admin/jobs?limit=${limit}`);
}

export async function adminGetJob(id: string): Promise<Job> {
  return api<Job>(`/api/admin/jobs/${id}`);
}

export async function adminResyncAllSpecies(): Promise<Job> {
  return api('/api/admin/species/resync-all', { method: 'POST' });
}

export async function adminUploadImage(file: File): Promise<{ url: string; path: string }> {
  const fd = new FormData();
  fd.append('file', file);
  return uploadForm('/api/admin/upload-image', fd);
}

export async function adminGetSpecies(id: string): Promise<Species> {
  return api<Species>(`/api/admin/species/${id}`);
}

export interface GalleryCandidate {
  url: string;
  attribution: string;
  license: string;
  source: 'inaturalist' | 'wikimedia' | 'manual';
  source_url?: string;
}

export async function adminFetchGalleryCandidates(
  speciesId: string
): Promise<{ inaturalist: GalleryCandidate[]; wikimedia: GalleryCandidate[] }> {
  return api(`/api/admin/species/${speciesId}/fetch-gallery`, { method: 'POST' });
}

export async function adminCancelJob(id: string): Promise<void> {
  await api(`/api/admin/jobs/${id}/cancel`, { method: 'POST' });
}

export async function adminBackfillLineages(): Promise<Job> {
  return api('/api/admin/backfill-lineages', { method: 'POST' });
}
