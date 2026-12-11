/** GenBank records and 3D structures. */
import { api } from './client';

export async function fetchGeneGenbank(
  taxid: number,
  geneSymbol: string,
): Promise<{ genbank: string; gene_symbol: string; taxid: string }> {
  return api(`/api/species/${taxid}/fetch-gene-genbank`, {
    method: 'POST',
    body: JSON.stringify({ gene_symbol: geneSymbol }),
  });
}

export async function fetchGenbankByAccession(
  accession: string,
): Promise<{ genbank: string; accession: string }> {
  return api('/api/species/fetch-genbank-accession', {
    method: 'POST',
    body: JSON.stringify({ accession }),
  });
}

export interface StructureMeta {
  pdb_id: string;
  title: string;
  organism: string;
  resolution: number | null;
  method: string;
  year: number | null;
}

export async function searchStructuresByGene(gene: string, limit = 20): Promise<StructureMeta[]> {
  return api(`/api/species/structures/search?gene=${encodeURIComponent(gene)}&limit=${limit}`);
}

export async function getStructureMeta(pdbId: string): Promise<StructureMeta> {
  return api(`/api/species/structures/${pdbId}`);
}

export interface StructureRef {
  name: string;
  source: 'upload' | 'rcsb' | 'alphafold';
  pdb_id?: string;
  subpath?: string;
  format: 'pdb' | 'cif' | 'mmcif';
  description?: string;
  added_at?: string;
}

export async function updateStructureRefs(
  slug: string,
  speciesId: string,
  refs: StructureRef[],
): Promise<void> {
  await api(`/api/projects/${slug}/species/${speciesId}/structure-refs`, {
    method: 'PUT',
    body: JSON.stringify({ structure_refs: refs }),
  });
}
