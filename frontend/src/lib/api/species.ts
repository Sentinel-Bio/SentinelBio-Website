/** Species catalogue, taxonomy tree and assemblies. */
import { api } from './client';
import type { StructureRef } from './structures';

export interface Species {
  id: string;
  ncbi_tax_id: number | null;
  aphia_id: number | null;
  scientific_name: string;
  common_name: string | null;
  rank: string | null;
  taxonomy: Record<string, string>;
  data: Record<string, unknown>;
  image: { url: string; attribution: string; license: string; source: string } | null;
  needs_review: boolean;
  updated_at: string;
}

export interface ProjectSpecies extends Species {
  _role?: string;
  _notes?: string;
  _added_at?: string;
  _structure_refs?: StructureRef[];
}

export async function getSpecies(taxid: number): Promise<Species> {
  return api<Species>(`/api/species/${taxid}`);
}

export async function fetchSpeciesByTaxid(taxid: number): Promise<{ species: Species; slug: string }> {
  return api(`/api/species/fetch/${taxid}`, { method: 'POST' });
}

export async function resolveName(name: string): Promise<{ taxid: number; query: string }> {
  return api(`/api/species/resolve-name`, {
    method: 'POST',
    body: JSON.stringify({ name })
  });
}

export interface SpeciesFilters {
  q?: string;
  rank?: string;
  kingdom?: string;
  phylum?: string;
  class?: string;
  order?: string;
  family?: string;
  genus?: string;
}

/** Serialise species list filters into a query string (shared with admin.ts). */
export function toQuery(f: SpeciesFilters): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) {
    if (v && String(v).trim()) params.set(k, String(v).trim());
  }
  const s = params.toString();
  return s ? `?${s}` : '';
}

export async function listSpecies(filters: SpeciesFilters = {}): Promise<Species[]> {
  return api<Species[]>(`/api/species${toQuery(filters)}`);
}

export async function getDescendantsSample(taxid: number, limit = 12): Promise<Species[]> {
  return api<Species[]>(`/api/species/${taxid}/descendants?limit=${limit}`);
}

export async function resolveAncestors(
  names: string[]
): Promise<Record<string, { ncbi_tax_id: number; scientific_name: string; rank: string } | null>> {
  return api('/api/species/resolve-ancestors', {
    method: 'POST',
    body: JSON.stringify({ names })
  });
}

export interface TreeNode {
  name: string;
  rank: string | null;
  taxid: number | null;
  children: TreeNode[];
}

export async function getLifeTree(root = 'Eukaryota'): Promise<TreeNode> {
  return api<TreeNode>(`/api/species/tree?root=${encodeURIComponent(root)}`);
}

export async function getSubtree(taxid: number): Promise<TreeNode> {
  return api<TreeNode>(`/api/species/${taxid}/subtree`);
}

export interface Assembly {
  accession: string;
  name: string;
  category: string;
  level: string;
  submitter: string;
  submission_date: string;
  size_mb: number | null;
  ftp_url: string;
  type: 'GCF' | 'GCA' | 'NUC' | 'other';
  source_db?: string; // 'nuccore' for viral/organelle genome records
  is_refseq?: boolean;
}

export async function listAssemblies(taxid: number, limit = 100): Promise<Assembly[]> {
  return api<Assembly[]>(`/api/species/${taxid}/assemblies?limit=${limit}`);
}

export interface Trait {
  label: string;
  value: string;
  unit?: string | null;
  source?: string;
}
