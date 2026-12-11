/** Tool registry and tool runs. */
import { api, uploadForm } from './client';

export async function renameRun(
  slug: string, runId: string, newLabel: string
): Promise<any> {
  return api(`/api/projects/${slug}/runs/${runId}`, {
    method: 'PATCH',
    body: JSON.stringify({ label: newLabel }),
  });
}

export interface ToolDef {
  id: string;
  label: string;
  description: string;
  input_kind: 'fastq_upload' | 'fasta_upload' | 'aligned_fasta' | 'multi_fasta' | 'none';
  /** Picker section, e.g. "Alignment & phylogeny". */
  category: string;
  inputs: Record<string, any>;
  params: Array<{
    name: string; type: string; label: string;
    default?: any; min?: number; max?: number;
    options?: string[]; help?: string;
    kind?: string; category?: string;
  }>;
}

export interface ToolRun {
  id: string;
  project_id: string;
  tool: string;
  label: string | null;
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
  progress: number;
  error: string | null;
  logs?: string | null;
  inputs: Record<string, any>;
  params?: Record<string, any>;
  result: any | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
}

export async function listToolRegistry(): Promise<ToolDef[]> {
  return api('/api/projects/tools/registry');
}

export async function listToolRuns(slug: string): Promise<ToolRun[]> {
  return api(`/api/projects/${slug}/runs`);
}

export async function getToolRun(slug: string, runId: string): Promise<ToolRun> {
  return api(`/api/projects/${slug}/runs/${runId}`);
}

export async function deleteToolRun(slug: string, runId: string): Promise<void> {
  await api(`/api/projects/${slug}/runs/${runId}`, { method: 'DELETE' });
}

export async function retryToolRun(slug: string, runId: string): Promise<ToolRun> {
  return api(`/api/projects/${slug}/runs/${runId}/retry`, { method: 'POST' });
}

export async function createToolRun(
  slug: string,
  input: { tool: string; label?: string; inputs: Record<string, any>; params?: Record<string, any> },
): Promise<ToolRun> {
  return api(`/api/projects/${slug}/runs`, {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export async function createToolRunWithUpload(
  slug: string,
  args: {
    tool: string;
    label?: string;
    file: File;
    species_id?: string;
    params?: Record<string, any>;
  }
): Promise<ToolRun> {
  const fd = new FormData();
  fd.append('file', args.file);
  fd.append('tool', args.tool);
  if (args.label) fd.append('label', args.label);
  if (args.species_id) fd.append('species_id', args.species_id);
  if (args.params) fd.append('params_json', JSON.stringify(args.params));
  return uploadForm(`/api/projects/${slug}/runs/upload`, fd);
}

export async function getJob(jobId: string): Promise<{
  id: string;
  status: 'queued' | 'running' | 'done' | 'failed';
  progress: number;
  result: any;
  error: string | null;
}> {
  return api(`/api/projects/jobs/${jobId}`);
}

/** Publication-style Methods text generated from the project's finished runs. */
export async function getProjectMethods(
  slug: string
): Promise<{ markdown: string; n_runs: number }> {
  return api(`/api/projects/${slug}/methods`);
}
