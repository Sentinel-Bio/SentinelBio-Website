<!--
  struct_align: load every superposed PDB into one Mol* scene, plus the
  structure-derived alignment FASTA. Output files are classified by name suffix.
-->
<script lang="ts">
  import { onMount } from 'svelte';
  import { getProjectFileText } from '$lib/api';
  import AlignmentViewer from '$lib/AlignmentViewer.svelte';
  import SuperpositionViewer from '$lib/SuperpositionViewer.svelte';
  import type { ResultProps } from './types';

  let { run, projectSlug }: ResultProps = $props();

  const COLORS = [0x4fa8e0, 0xe0a040, 0x7fd89c, 0xc97fd8, 0xe06868, 0x68c9c9, 0xb0b040, 0xd87fa8];

  let fetched = $state(false);
  // True from first paint until the output files are loaded (no flash of "not found").
  const loading = $derived(!fetched && !!run.result?.output_file_ids?.length);
  let structures = $state<Array<{ name: string; data: string; color: number }> | null>(null);
  let alignmentText = $state<string | null>(null);

  onMount(async () => {
    const ids: string[] | undefined = run.result?.output_file_ids;
    if (!ids?.length) return;
    try {
      const files = await Promise.all(
        ids.map((id) => getProjectFileText(projectSlug, id).catch(() => null))
      );
      const structs: Array<{ name: string; data: string; color: number }> = [];
      let ci = 0;
      // Reference first (so it's color 0), then superposed mobiles.
      const ref = files.find((f) => f && /_reference\.pdb$/.test(f.name));
      if (ref) structs.push({ name: ref.name.replace(/_reference\.pdb$/, ''), data: ref.text, color: COLORS[ci++] });
      for (const f of files) {
        if (!f) continue;
        if (/_superposed\.pdb$/.test(f.name)) {
          structs.push({ name: f.name.replace(/_superposed\.pdb$/, ''), data: f.text, color: COLORS[ci++ % COLORS.length] });
        }
      }
      if (structs.length) structures = structs;
      const aln = files.find((f) => f && /_structure_alignment\.fasta$/.test(f.name));
      if (aln) alignmentText = aln.text;
    } catch (e) {
      console.warn('struct_align viewer fetch failed', e);
    }
    fetched = true;
  });
</script>

{#if loading}
  <p class="dim mono msg">Loading superposition…</p>
{:else if structures && structures.length}
  <div class="struct-result">
    <SuperpositionViewer {structures} height={520} />
    {#if run.result?.pairwise?.length}
      <div class="pair-metrics mono">
        <div class="pair-head dim">
          pair · TM-score · RMSD (Å) · aligned · structβ-ID · engine
        </div>
        {#each run.result.pairwise as p}
          <div class="pair-row">
            {p.mobile} → {p.reference}
            · {p.tm_score_ref ?? '—'}
            · {p.rmsd?.toFixed?.(2) ?? p.rmsd}
            · {p.aligned_length}
            · {(p.structure_seq_identity * 100)?.toFixed?.(1) ?? '—'}%
            · {p.engine}
          </div>
        {/each}
      </div>
    {/if}
    {#if alignmentText}
      <details open>
        <summary class="mono dim">Structure-derived alignment</summary>
        <AlignmentViewer fasta={alignmentText} height={400} />
      </details>
    {/if}
  </div>
{:else}
  <p class="dim mono msg">
    No superposed structures found. If this run used seq_guided mode or
    US-align isn't installed, check the run log and the Files tab.
  </p>
{/if}

<style>
  .msg { padding: 2rem; }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
  .dim { color: var(--fg-dim); }
  .struct-result { display: flex; flex-direction: column; gap: 0.8rem; padding: 0.5rem; }
  .pair-metrics { font-size: 0.76rem; border: 1px solid var(--border); border-radius: 3px; overflow: hidden; }
  .pair-head { padding: 0.35rem 0.6rem; background: var(--bg-inset); border-bottom: 1px solid var(--border); }
  .pair-row { padding: 0.3rem 0.6rem; border-bottom: 1px solid var(--border); }
  .pair-row:last-child { border-bottom: none; }
</style>
