<!--
  Shared chrome for "summary card" tool results: padded scroll area, an <h4> title,
  and the small text helpers (.mono/.dim/.small/.error-text/.stats-block) the card
  bodies use. Styles reach slot content via :global, scoped under .trim-result so
  nothing leaks into nested viewers.
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  let { children }: { children: Snippet } = $props();
</script>

<div class="trim-result">{@render children()}</div>

<style>
  .trim-result { padding: 1rem; overflow-y: auto; }
  .trim-result :global(h4) { margin: 0 0 0.5rem; }
  .trim-result :global(.mono) { font-family: var(--font-mono);
    font-weight: 500; }
  .trim-result :global(.dim) { color: var(--fg-dim); }
  .trim-result :global(.small) { font-size: 0.78rem; }
  .trim-result :global(.error-text) { color: #c93535; }
  .trim-result :global(.stats-block) {
    background: var(--bg-inset);
    padding: 0.75rem;
    font-size: 0.78rem;
    font-family: var(--font-mono);
    font-weight: 500;
    overflow: auto;
    max-height: 400px;
  }
  .trim-result :global(.annot-table) {
    width: 100%;
    border-collapse: collapse;
    margin: 0.5rem 0;
    font-size: 0.76rem;
  }
  .trim-result :global(.annot-table th),
  .trim-result :global(.annot-table td) {
    padding: 0.3rem 0.4rem;
    border-bottom: 1px solid var(--border);
    text-align: left;
    vertical-align: top;
  }
  .trim-result :global(.annot-table th) {
    color: var(--fg-muted);
    font-weight: normal;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-size: 0.76rem;
  }
  .trim-result :global(.annot-table tbody tr.row-failed) { color: var(--fg-dim); }
  .trim-result :global(.annot-table tbody tr.row-failed td) { color: #c93535; }
  .trim-result :global(.annot-table .nterm) {
    font-size: 0.76rem;
    background: var(--bg-inset);
    padding: 0.1rem 0.3rem;
    word-break: break-all;
  }
</style>
