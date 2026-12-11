<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>Structure predicted (ColabFold)</h4>
  <p class="mono">
    <strong>{r.name}</strong>
    · {r.n_residues} residues
  </p>
  {#if r.scores?.plddt_mean !== undefined}
    <p class="mono">
      Mean pLDDT: <strong>{r.scores.plddt_mean.toFixed(1)}</strong>
      (min {r.scores.plddt_min?.toFixed(0)},
      max {r.scores.plddt_max?.toFixed(0)})
      {#if r.scores.ptm !== undefined}
        · pTM: {r.scores.ptm.toFixed(3)}
      {/if}
    </p>
    <p class="mono dim small">
      pLDDT &gt; 90 = very confident · 70-90 = confident · 50-70 = low ·
      &lt; 50 = very low (likely disordered)
    </p>
  {/if}
  <p class="mono dim small">
    PDB saved to project files — open it to view in 3D.
  </p>
  <details>
    <summary class="mono dim small">ColabFold log tail</summary>
    <pre class="stats-block">{r.stdout_tail}</pre>
  </details>
</ResultCard>
