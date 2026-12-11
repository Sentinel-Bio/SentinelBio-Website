<!-- Fallback: unknown tool, or a run without a usable result. -->
<script lang="ts">
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
</script>

<pre class="raw-result">{JSON.stringify(run.result, null, 2)}</pre>

<style>
  .raw-result {
    height: 100%; overflow: auto;
    padding: 1rem;
    font-family: var(--font-mono);
    font-weight: 500;
    font-size: 0.78rem;
  }
</style>
