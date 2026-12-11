<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>Region extracted</h4>
  <p class="mono">
    {r.seq_id}:{r.start}-{r.end}
    ({r.length} bp)
    {#if r.gene}· gene: <strong>{r.gene}</strong>{/if}
  </p>
  <p class="mono dim small">
    Extracted via {r.extractor}.
    Output FASTA saved to the Files tab.
  </p>
</ResultCard>
