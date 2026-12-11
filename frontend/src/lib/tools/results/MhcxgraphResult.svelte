<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>MHCXGraph structural conservation</h4>
  <p class="mono">
    Mode: <strong>{r.run_mode}</strong> ·
    {r.n_structures} structures
  </p>
  <p class="mono dim small">
    {(r.structures ?? []).map((s: any) => s.name).join(" · ")}
  </p>
  {#if r.summary?.frame_files}
    <p class="mono small">
      {r.summary.frame_files.length} frame file(s)
      · {r.summary.total_json_files} total JSON
    </p>
  {/if}
  <p class="mono dim small">
    tar.gz + summary saved. Use Conservation tab to highlight
    frame residues on a structure.
  </p>
  <details>
    <summary class="mono dim small">stdout tail</summary>
    <pre class="stats-block">{r.stdout_tail}</pre>
  </details>
</ResultCard>
