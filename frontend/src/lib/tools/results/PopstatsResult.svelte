<script lang="ts">
  import PopStatsReport from '$lib/PopStatsReport.svelte';
  import type { ResultProps } from './types';
  let { run }: ResultProps = $props();
</script>

<PopStatsReport result={run.result} />
