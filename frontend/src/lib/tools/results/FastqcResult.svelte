<script lang="ts">
  import FastqcReport from '$lib/FastqcReport.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
</script>

<FastqcReport result={run.result} />
