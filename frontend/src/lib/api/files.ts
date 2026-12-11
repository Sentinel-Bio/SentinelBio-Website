/** Project files (server storage) and NCBI fetches into a project. */
import { api, authedFetch, saveBlob, uploadForm } from './client';

export interface ProjectFile {
  id: string;
  project_id: string;
  owner_id: string;
  name: string;
  storage_path: string;
  size: number;
  sha256: string | null;
  mime_hint: 'fasta' | 'fastq' | 'pdb' | 'cif' | 'newick' | 'gzip' | 'other' | string;
  source: 'upload' | 'ncbi' | 'tool';
  source_metadata: Record<string, any>;
  tool_run_id: string | null;
  species_id: string | null;
  created_at: string;
}

export interface ProjectFileFilters {
  kind?: string;
  category?: string;
  species_id?: string;
  // Smart filters that match against source_metadata (incl. inferred).
  gene?: string;
  meta_kind?: string;
  tool?: string;
  species_ids?: string[];
  name_substring?: string;
}

export async function listProjectFiles(
  slug: string,
  filters: ProjectFileFilters = {}
): Promise<ProjectFile[]> {
  const params = new URLSearchParams();
  if (filters.kind) params.set('kind', filters.kind);
  if (filters.category) params.set('category', filters.category);
  if (filters.species_id) params.set('species_id', filters.species_id);
  if (filters.gene) params.set('gene', filters.gene);
  if (filters.meta_kind) params.set('meta_kind', filters.meta_kind);
  if (filters.tool) params.set('tool', filters.tool);
  if (filters.species_ids?.length) params.set('species_ids', filters.species_ids.join(','));
  if (filters.name_substring) params.set('name_substring', filters.name_substring);
  const qs = params.toString();
  return api(`/api/projects/${slug}/files${qs ? `?${qs}` : ''}`);
}

export interface ProjectFileFacets {
  genes: string[];
  kinds: string[];
  tools: string[];
  categories: string[];
  species: Array<{ id: string; name: string; common?: string; code: string }>;
  n_files: number;
}

export async function getProjectFileFacets(slug: string): Promise<ProjectFileFacets> {
  return api(`/api/projects/${slug}/files/facets`);
}

export async function uploadProjectFile(
  slug: string,
  args: { file: File; species_id?: string }
): Promise<ProjectFile> {
  const fd = new FormData();
  fd.append('file', args.file);
  if (args.species_id) fd.append('species_id', args.species_id);
  return uploadForm(`/api/projects/${slug}/files`, fd);
}

export async function deleteProjectFile(slug: string, fileId: string): Promise<void> {
  await api(`/api/projects/${slug}/files/${fileId}`, { method: 'DELETE' });
}

export async function renameProjectFile(
  slug: string, fileId: string, newName: string
): Promise<ProjectFile> {
  return api(`/api/projects/${slug}/files/${fileId}`, {
    method: 'PATCH',
    body: JSON.stringify({ name: newName }),
  });
}

export async function bulkDownloadFiles(
  slug: string,
  fileIds: string[],
  format: 'zip' | 'tar.gz' = 'zip',
): Promise<void> {
  // Hits the streaming endpoint with credentials, then triggers a browser save.
  const res = await authedFetch(`/api/projects/${slug}/files/bulk-download`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ file_ids: fileIds, format }),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => '');
    throw new Error(`bulk download failed: ${res.status} ${errText}`);
  }
  saveBlob(await res.blob(), `${slug}_files.${format}`);
}

export async function getProjectFileText(
  slug: string,
  fileId: string
): Promise<{ id: string; name: string; size: number; mime_hint: string; text: string }> {
  return api(`/api/projects/${slug}/files/${fileId}/text`);
}

/** Stream-download a file: fetch with auth, blob, trigger save dialog. */
export async function downloadProjectFile(slug: string, file: ProjectFile): Promise<void> {
  const r = await authedFetch(`/api/projects/${slug}/files/${file.id}/download`);
  if (!r.ok) throw new Error(`${r.status}: ${r.statusText}`);
  saveBlob(await r.blob(), file.name);
}

export interface QueuedJob {
  status: 'queued';
  run_id: string;
  tool: string;
  accession?: string;
}

export async function fetchNcbiAssemblyToProject(
  slug: string,
  args: { accession: string; taxid: number; species_id?: string }
): Promise<QueuedJob> {
  return api(`/api/projects/${slug}/files/fetch-ncbi-assembly`, {
    method: 'POST',
    body: JSON.stringify(args),
  });
}

export interface GeneFetchResult {
  saved_files: ProjectFile[];
  warnings: string[];
  gene?: string;
  taxid?: number;
  n_saved?: number;
  selected_accession?: string;
  selected_title?: string;
}

export async function fetchNcbiGeneToProject(
  slug: string,
  args: {
    gene_symbol: string;
    taxid: number;
    species_id?: string;
    save_mrna?: boolean;
    save_genomic_region?: boolean;
    genomic_flank_bp?: number;
    extract_cds?: boolean;
    save_protein?: boolean;
    save_genbank?: boolean;
  }
): Promise<GeneFetchResult> {
  return api(`/api/projects/${slug}/files/fetch-ncbi-gene`, {
    method: 'POST',
    body: JSON.stringify(args),
  });
}
