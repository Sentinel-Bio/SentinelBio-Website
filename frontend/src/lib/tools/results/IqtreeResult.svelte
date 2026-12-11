<script lang="ts">
  import PhylogenyTree from '$lib/charts/PhylogenyTree.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
</script>

<div class="tree-result">
  <PhylogenyTree
    newick={run.result.newick}
    height={550}
    runLabel={run.label ?? run.tool}
  />
  <details>
    <summary class="mono dim">IQ-TREE report</summary>
    <pre class="report-text">{run.result.report}</pre>
  </details>
</div>

<style>
  .tree-result { padding: 0.5rem; overflow-y: auto; height: 100%; }
  .tree-result details {
    margin-top: 1rem;
    padding: 0 0.5rem;
  }
  .report-text {
    font-family: var(--font-mono);
    font-weight: 500;
    font-size: 0.76rem;
    background: var(--bg-inset);
    padding: 0.75rem;
    overflow: auto;
    max-height: 300px;
  }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
  .dim { color: var(--fg-dim); }
</style>
