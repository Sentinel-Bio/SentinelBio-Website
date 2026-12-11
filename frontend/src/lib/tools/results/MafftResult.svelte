<!-- MAFFT: load the saved aligned FASTA and show it in the alignment viewer. -->
<script lang="ts">
  import { onMount } from 'svelte';
  import { getProjectFileText } from '$lib/api';
  import AlignmentViewer from '$lib/AlignmentViewer.svelte';
  import type { ResultProps } from './types';

  let { run, projectSlug }: ResultProps = $props();

  let fetched = $state(false);
  // True from first paint until the output files are loaded (no flash of "not found").
  const loading = $derived(!fetched && !!run.result?.output_file_ids?.length);
  let alignmentText = $state<string | null>(null);

  onMount(async () => {
    const ids = run.result?.output_file_ids;
    if (!ids?.length) return;
    try {
      alignmentText = (await getProjectFileText(projectSlug, ids[0])).text;
    } catch (e) {
      console.warn('alignment fetch failed', e);
    }
    fetched = true;
  });
</script>

{#if loading}
  <p class="dim mono msg">Loading alignment…</p>
{:else if alignmentText}
  <AlignmentViewer fasta={alignmentText} height={650} />
{:else}
  <p class="dim mono msg">No alignment file found. Check the Files tab.</p>
{/if}

<style>
  .msg { padding: 2rem; }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
  .dim { color: var(--fg-dim); }
</style>
