<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>
    Gene annotation ·
    {r.tool_used ?? run.tool}
    {#if r.gene}· <strong>{r.gene}</strong>{/if}
  </h4>
  {#if r.per_genome_results}
    <p class="mono small">
      <strong>{r.n_successful}</strong> of
      {r.n_genomes_processed} genome{r.n_genomes_processed === 1 ? "" : "s"}
      annotated successfully
      {#if r.n_failed > 0}
        · <span class="error-text">{r.n_failed} failed</span>
      {/if}
    </p>
    <table class="annot-table mono small">
      <thead>
        <tr>
          <th>Genome</th>
          <th>Species</th>
          <th>Status</th>
          <th>CDS bp</th>
          <th>Protein aa</th>
          <th>Contig</th>
          <th>N-term (first 30 aa)</th>
        </tr>
      </thead>
      <tbody>
        {#each r.per_genome_results as g}
          <tr class:row-failed={g.status === "failed"}>
            <td>{g.genome ?? g.genome_file_id?.slice(0, 8) ?? "—"}</td>
            <td>{g.species_code ?? "—"}</td>
            <td>{g.status}</td>
            <td>{g.cds_length ?? "—"}</td>
            <td>{g.protein_length ?? "—"}</td>
            <td>{g.contig ?? "—"}</td>
            <td><code class="nterm">{g.protein_first_30aa ?? g.error ?? "—"}</code></td>
          </tr>
        {/each}
      </tbody>
    </table>
  {:else}
    <p class="mono dim small">No per-genome results in this run.</p>
  {/if}
  <p class="mono dim small">
    Files saved with prefix
    <code>{r.tool_used ?? "annotate"}.&lt;SpCode&gt;_{r.gene ?? "gene"}_&lt;kind&gt;</code>
    and linked to the corresponding species.
  </p>
</ResultCard>
