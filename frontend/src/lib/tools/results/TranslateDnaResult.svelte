<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>DNA → protein translation</h4>
  <p class="mono">
    Input: <strong>{r.input}</strong>
    ({r.input_mime})
  </p>
  <p class="mono">
    Strategy: <strong>{r.strategy_used}</strong>
    · {r.n_records} record(s)
    · {r.total_aa} aa total
  </p>
  {#if r.warnings && r.warnings.length > 0}
    <div class="mono small" style:color="#e0b060">
      {#each r.warnings as w}
        <p>⚠ {w}</p>
      {/each}
    </div>
  {/if}
  <p class="mono dim small">Protein FASTA saved to project files.</p>
  {#if r.per_record}
    <details>
      <summary class="mono dim small">per-record breakdown</summary>
      <ul class="mono small" style:padding-left="1rem">
        {#each r.per_record as rec}
          <li>{rec.header.split(" ")[0]} — {rec.length_aa} aa</li>
        {/each}
      </ul>
    </details>
  {/if}
</ResultCard>
