<!--
  Modal shell for viewing a finished tool run. Which component renders the body is
  decided by the registry in ./results/index.ts — nothing tool-specific lives here.
-->
<script lang="ts">
  import type { ToolRun } from '$lib/api';
  import { resolveResultRenderer } from './results';

  interface Props {
    run: ToolRun;
    projectSlug: string;
    onclose: () => void;
  }
  let { run, projectSlug, onclose }: Props = $props();

  const Renderer = $derived(resolveResultRenderer(run));
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onclose()} />

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="viewer-backdrop" onclick={onclose}>
  <div
    class="viewer-modal"
    role="dialog"
    aria-modal="true"
    aria-label="{run.tool} result"
    tabindex="-1"
    onclick={(e) => e.stopPropagation()}
    onkeydown={(e) => e.stopPropagation()}
  >
    <div class="viewer-head">
      <div class="mono">{run.tool} · {run.label ?? ''}</div>
      <button onclick={onclose}>Close</button>
    </div>
    <div class="viewer-body">
      <Renderer {run} {projectSlug} />
    </div>
  </div>
</div>

<style>
  .viewer-backdrop {
    position: fixed; inset: 0;
    background: rgba(0, 0, 0, 0.7);
    z-index: 50;
    display: grid; place-items: center;
    padding: 1rem;
  }
  .viewer-modal {
    width: 90vw; max-width: 1400px;
    height: 85vh;
    background: var(--bg-raised);
    border: 1px solid var(--border-strong);
    display: flex; flex-direction: column;
  }
  .viewer-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0.75rem 1rem;
    border-bottom: 1px solid var(--border);
  }
  .viewer-body { flex: 1 1 auto; min-height: 0; overflow: auto; }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
</style>
