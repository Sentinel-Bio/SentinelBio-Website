<script lang="ts">
  /** Pushpin toggle used to keep a project on the home page. */
  let {
    pinned,
    onToggle,
    label = false,
    disabled = false
  }: { pinned: boolean; onToggle: () => void; label?: boolean; disabled?: boolean } = $props();
</script>

<button
  type="button"
  class="pin"
  class:on={pinned}
  class:with-label={label}
  aria-pressed={pinned}
  {disabled}
  title={pinned ? 'Pinned to the home page. Click to unpin.' : 'Pin to the home page'}
  onclick={onToggle}
>
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill={pinned ? 'currentColor' : 'none'} stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">
    <path d="M9 3h6l-1 6 3 3v2H7v-2l3-3-1-6Z" />
    <path d="M12 14v7" />
  </svg>
  {#if label}<span>{pinned ? 'Pinned to home page' : 'Pin to home page'}</span>{:else}<span class="sr">{pinned ? 'Unpin' : 'Pin'}</span>{/if}
</button>

<style>
  .pin {
    display: inline-flex; align-items: center; gap: 0.5rem;
    padding: 0.4rem; border: 1px solid var(--border-strong); background: transparent;
    color: var(--fg-muted); cursor: pointer; border-radius: 2px;
    text-transform: none; letter-spacing: 0; font-family: var(--font-body); font-weight: 500; font-size: 0.95rem;
  }
  .pin.with-label { padding: 0.55rem 0.9rem; }
  .pin:hover:not(:disabled) { color: var(--accent); border-color: var(--accent); background: var(--accent-dim); }
  .pin.on { color: var(--accent); border-color: var(--accent); background: var(--accent-dim); }
  .pin:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
