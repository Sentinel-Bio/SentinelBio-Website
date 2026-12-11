<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>Cutadapt summary</h4>
  <p class="mono dim">{r.cmd}</p>
  <pre class="stats-block">{JSON.stringify(r.stats, null, 2)}</pre>
  {#if r.output_file_ids?.length}
    <p class="mono dim small">
      Trimmed FASTQ saved as project file — find it in the Files tab.
    </p>
  {/if}
</ResultCard>
