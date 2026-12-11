/** Projects, their species membership, narrative and targets. */
import { api } from './client';
import type { ProjectSpecies } from './species';

export interface Project {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  notes: string | null;
  owner_id: string;
  visibility: 'private' | 'unlisted' | 'public';
  research_question: string | null;
  hypotheses: string[];
  objectives: string[];
  status: 'planning' | 'active' | 'paused' | 'done' | 'archived';
  created_at: string;
  updated_at: string;
  species?: ProjectSpecies[];
  targets?: Target[];
  folder_label: string | null;
  /** Kept on the owner's home page. */
  pinned?: boolean;
  /** The caller's effective role on this project (set by GET /projects/{slug}). */
  my_role?: 'owner' | 'editor' | 'viewer';
}

export async function listProjects(): Promise<Project[]> {
  return api<Project[]>('/api/projects');
}

export async function createProject(input: {
  name: string;
  description?: string;
  notes?: string;
  visibility?: 'private' | 'unlisted' | 'public';
  research_question?: string;
  hypotheses?: string[];
  objectives?: string[];
  status?: Project['status'];
  pinned?: boolean;
}): Promise<Project> {
  return api('/api/projects', { method: 'POST', body: JSON.stringify(input) });
}

export async function getProject(slug: string): Promise<Project> {
  return api<Project>(`/api/projects/${slug}`);
}

export async function updateProject(
  slug: string,
  patch: Partial<{
    name: string;
    description: string;
    notes: string;
    visibility: 'private' | 'unlisted' | 'public';
    research_question: string;
    hypotheses: string[];
    objectives: string[];
    status: Project['status'];
    pinned: boolean;
  }>
): Promise<Project> {
  return api(`/api/projects/${slug}`, {
    method: 'PATCH',
    body: JSON.stringify(patch)
  });
}

/** Which proof deleting needs: the account password, or (Google-only accounts) the project name. */
export async function deleteCheck(slug: string): Promise<'password' | 'name'> {
  const r = await api<{ method: 'password' | 'name' }>(`/api/projects/${slug}/delete-check`);
  return r.method;
}

export async function deleteProject(
  slug: string,
  proof: { password?: string; project_name?: string }
): Promise<void> {
  await api(`/api/projects/${slug}/delete`, { method: 'POST', body: JSON.stringify(proof) });
}

export async function addSpeciesToProject(
  slug: string,
  ref: { species_id?: string; ncbi_tax_id?: number; role?: string; notes?: string }
): Promise<void> {
  await api(`/api/projects/${slug}/species`, {
    method: 'POST',
    body: JSON.stringify(ref)
  });
}

export async function updateSpeciesRole(
  slug: string,
  speciesId: string,
  patch: { role?: string; notes?: string }
): Promise<void> {
  await api(`/api/projects/${slug}/species/${speciesId}`, {
    method: 'PATCH',
    body: JSON.stringify(patch)
  });
}

export async function removeSpeciesFromProject(
  slug: string,
  speciesId: string
): Promise<void> {
  await api(`/api/projects/${slug}/species/${speciesId}`, { method: 'DELETE' });
}

export async function getNarrative(slug: string): Promise<{ narrative: string }> {
  return api<{ narrative: string }>(`/api/projects/${slug}/narrative`);
}

export async function updateNarrative(slug: string, narrative: string): Promise<void> {
  await api(`/api/projects/${slug}/narrative`, {
    method: 'PUT',
    body: JSON.stringify({ narrative })
  });
}

export interface Target {
  id: string;
  project_id: string;
  name: string;
  kind: 'gene' | 'protein' | 'exon' | 'region' | 'primer' | 'marker' | 'transcript' | 'domain' | 'other';
  gene_symbol: string | null;
  accession: string | null;
  region: string | null;
  species_id: string | null;
  notes: string | null;
  sort_order: number;
  created_at: string;
  updated_at: string;
}

export async function createTarget(
  slug: string,
  input: Omit<Target, 'id' | 'project_id' | 'created_at' | 'updated_at'>
): Promise<Target> {
  return api(`/api/projects/${slug}/targets`, {
    method: 'POST',
    body: JSON.stringify(input)
  });
}

export async function updateTarget(
  slug: string,
  targetId: string,
  patch: Partial<Omit<Target, 'id' | 'project_id' | 'created_at' | 'updated_at'>>
): Promise<Target> {
  return api(`/api/projects/${slug}/targets/${targetId}`, {
    method: 'PATCH',
    body: JSON.stringify(patch)
  });
}

export async function deleteTarget(slug: string, targetId: string): Promise<void> {
  await api(`/api/projects/${slug}/targets/${targetId}`, { method: 'DELETE' });
}
