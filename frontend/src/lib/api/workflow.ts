/** Project workflow steps. */
import { api } from './client';

export interface WorkflowStep {
  id: string;
  project_id: string;
  name: string;
  description: string | null;
  kind: 'manual' | 'external_tool' | 'backend_job' | 'file_upload' | 'review';
  status: 'pending' | 'in_progress' | 'blocked' | 'done' | 'skipped';
  sort_order: number;
  external_url: string | null;
  external_tool_name: string | null;
  backend_job_type: string | null;
  backend_job_params: Record<string, unknown> | null;
  backend_run_id: string | null;
  input_refs: Array<{ kind: string; ref: string; [k: string]: unknown }>;
  output_data: Record<string, unknown>;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export async function listWorkflowSteps(slug: string): Promise<WorkflowStep[]> {
  return api<WorkflowStep[]>(`/api/projects/${slug}/steps`);
}

export async function createWorkflowStep(
  slug: string,
  input: Partial<Omit<WorkflowStep, 'id' | 'project_id' | 'created_at' | 'updated_at'>> & {
    name: string;
    kind: WorkflowStep['kind'];
  }
): Promise<WorkflowStep> {
  return api(`/api/projects/${slug}/steps`, {
    method: 'POST',
    body: JSON.stringify(input)
  });
}

export async function updateWorkflowStep(
  slug: string,
  stepId: string,
  patch: Partial<Omit<WorkflowStep, 'id' | 'project_id' | 'created_at' | 'updated_at'>>
): Promise<WorkflowStep> {
  return api(`/api/projects/${slug}/steps/${stepId}`, {
    method: 'PATCH',
    body: JSON.stringify(patch)
  });
}

export async function deleteWorkflowStep(slug: string, stepId: string): Promise<void> {
  await api(`/api/projects/${slug}/steps/${stepId}`, { method: 'DELETE' });
}

export async function reorderWorkflowSteps(
  slug: string,
  stepIdsInOrder: string[]
): Promise<void> {
  await api(`/api/projects/${slug}/steps/reorder`, {
    method: 'POST',
    body: JSON.stringify({ step_ids_in_order: stepIdsInOrder })
  });
}
