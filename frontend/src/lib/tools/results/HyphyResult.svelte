<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>HyPhy {r.method?.toUpperCase()} results</h4>
  <p class="mono">
    {r.n_sequences} sequences ·
    {r.n_codons} codons
  </p>
  {#if r.summary}
    <p class="mono">
      Under purifying selection: <strong>{r.summary.n_negative_selection}</strong> sites ·
      Under positive selection: <strong>{r.summary.n_positive_selection}</strong> sites ·
      Neutral: {r.summary.n_neutral}
      (p &lt; {r.summary.p_threshold})
    </p>
  {/if}
  <p class="mono dim small">
    Saved as .fel.json + .fel.tsv. To project ω onto a structure,
    go to the Conservation tab and select this run's JSON.
  </p>
</ResultCard>
