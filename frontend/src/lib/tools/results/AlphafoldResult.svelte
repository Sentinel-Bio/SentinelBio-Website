<script lang="ts">
  import ResultCard from './ResultCard.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
  const r = $derived(run.result);
</script>

<ResultCard>
  <h4>AlphaFold DB structure fetched</h4>
  <p class="mono">
    UniProt <strong>{r.uniprot_accession}</strong>
    {#if r.gene_symbol}· {r.gene_symbol}{/if}
  </p>
  {#if r.alphafold_meta}
    <p class="mono dim small">
      {r.alphafold_meta.organismScientificName ?? ""}
      · {r.alphafold_meta.uniprotDescription ?? ""}
      · model v{r.alphafold_meta.latestVersion ?? "?"}
    </p>
  {/if}
  <p class="mono dim small">
    PDB saved to project files — open it from the Files tab to view in 3D.
  </p>
</ResultCard>
