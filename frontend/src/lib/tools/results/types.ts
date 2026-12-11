import type { ToolRun } from '$lib/api';

/** Props every tool-result component receives. */
export interface ResultProps {
  run: ToolRun;
  projectSlug: string;
}
