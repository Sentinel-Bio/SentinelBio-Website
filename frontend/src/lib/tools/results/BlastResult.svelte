<script lang="ts">
  import BlastReport from '$lib/BlastReport.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
</script>

<BlastReport result={run.result} />
