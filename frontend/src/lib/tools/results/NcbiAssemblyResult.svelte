<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>Assembly downloaded</h4>
  <p class="mono">
    <strong>{r.accession}</strong>
    · {(r.size_bytes / 1e9).toFixed(2)} GB
  </p>
  <p class="mono dim small">
    Saved as project file — find it in the Files tab.
  </p>
  <pre class="stats-block">{JSON.stringify(r, null, 2)}</pre>
</ResultCard>
