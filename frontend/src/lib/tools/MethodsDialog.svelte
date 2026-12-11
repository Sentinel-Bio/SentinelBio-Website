<!--
  Shows the auto-generated Methods section (software versions, non-default parameters,
  input checksums, references) for the project's finished runs, with copy/download.
-->
<script lang="ts">
  import { onMount } from 'svelte';
  import { getProjectMethods, saveBlob } from '$lib/api';

  interface Props {
    projectSlug: string;
    onclose: () => void;
  }
  let { projectSlug, onclose }: Props = $props();

  let markdown = $state('');
  let nRuns = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let copied = $state(false);

  onMount(async () => {
    try {
      const res = await getProjectMethods(projectSlug);
      markdown = res.markdown;
      nRuns = res.n_runs;
    } catch (e) {
      error = e instanceof Error ? e.message : 'failed to load methods';
    }
    loading = false;
  });

  async function copy() {
    try {
      await navigator.clipboard.writeText(markdown);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      error = 'clipboard unavailable — select the text and copy manually';
    }
  }

  function download() {
    saveBlob(new Blob([markdown], { type: 'text/markdown' }), `${projectSlug}_methods.md`);
  }
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onclose()} />

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="backdrop" onclick={onclose}>
  <div
    class="modal"
    role="dialog"
    aria-modal="true"
    aria-label="Methods"
    tabindex="-1"
    onclick={(e) => e.stopPropagation()}
    onkeydown={(e) => e.stopPropagation()}
  >
    <div class="head">
      <div class="mono">Methods · {nRuns} completed run{nRuns === 1 ? '' : 's'}</div>
      <div class="btns">
        <button onclick={copy} disabled={!markdown}>{copied ? 'Copied' : 'Copy'}</button>
        <button onclick={download} disabled={!markdown}>Download .md</button>
        <button onclick={onclose}>Close</button>
      </div>
    </div>
    <div class="body">
      {#if loading}
        <p class="dim mono">Loading…</p>
      {:else if error}
        <p class="err mono">{error}</p>
      {:else}
        <p class="dim mono hint">
          Generated from what was recorded when each run executed — tool versions,
          non-default parameters and input checksums — not from the current server state.
        </p>
        <pre>{markdown}</pre>
      {/if}
    </div>
  </div>
</div>

<style>
  .backdrop {
    position: fixed; inset: 0; z-index: 50;
    background: rgba(0, 0, 0, 0.7);
    display: grid; place-items: center; padding: 1rem;
  }
  .modal {
    width: 90vw; max-width: 60rem; height: 80vh;
    background: var(--bg-raised);
    border: 1px solid var(--border-strong);
    display: flex; flex-direction: column;
  }
  .head {
    display: flex; justify-content: space-between; align-items: center; gap: 1rem;
    padding: 0.75rem 1rem; border-bottom: 1px solid var(--border);
  }
  .btns { display: flex; gap: 0.4rem; }
  .body { flex: 1 1 auto; min-height: 0; overflow: auto; padding: 1rem; }
  pre {
    white-space: pre-wrap; word-break: break-word;
    font-family: var(--font-mono);
    font-weight: 500; font-size: 0.78rem; line-height: 1.5; margin: 0;
  }
  .hint { font-size: 0.76rem; margin: 0 0 0.8rem; }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
  .dim { color: var(--fg-dim); }
  .err { color: #c93535; }
</style>
