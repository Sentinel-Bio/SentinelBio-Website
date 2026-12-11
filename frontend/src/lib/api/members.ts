/** Project members (collaborators). */
import { api } from './client';

export interface ProjectMember {
  id: string;
  project_id: string;
  user_id: string | null;
  email: string | null;
  role: 'owner' | 'editor' | 'viewer';
  invited_by: string | null;
  invited_at: string | null;
  accepted_at: string | null;
  is_owner_row: boolean;
}

export async function listProjectMembers(slug: string): Promise<ProjectMember[]> {
  return api<ProjectMember[]>(`/api/projects/${slug}/members`);
}

export async function inviteProjectMember(
  slug: string,
  args: { email: string; role: 'editor' | 'viewer' }
): Promise<ProjectMember> {
  return api(`/api/projects/${slug}/members`, {
    method: 'POST',
    body: JSON.stringify(args),
  });
}

export async function updateProjectMemberRole(
  slug: string,
  memberId: string,
  role: 'editor' | 'viewer'
): Promise<ProjectMember> {
  return api(`/api/projects/${slug}/members/${memberId}`, {
    method: 'PATCH',
    body: JSON.stringify({ role }),
  });
}

export async function removeProjectMember(slug: string, memberId: string): Promise<void> {
  await api(`/api/projects/${slug}/members/${memberId}`, { method: 'DELETE' });
}
