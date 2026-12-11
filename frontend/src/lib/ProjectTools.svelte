<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import {
    listToolRegistry, listToolRuns,
    deleteToolRun, renameRun, retryToolRun,
    type ToolDef, type ToolRun, type Project,
  } from '$lib/api';
  import LogConsole from '$lib/LogConsole.svelte';
  import NewRunForm, { type Prefill } from '$lib/tools/NewRunForm.svelte';
  import ResultModal from '$lib/tools/ResultModal.svelte';
  import MethodsDialog from '$lib/tools/MethodsDialog.svelte';

  interface Props {
    project: Project;
    canEdit: boolean;
  }
  let { project, canEdit }: Props = $props();

  let tools = $state<ToolDef[]>([]);
  let runs = $state<ToolRun[]>([]);
  let loading = $state(true);
  let error = $state<string | null>(null);

  // New-run form (its own state lives in NewRunForm).
  let pickerOpen = $state(false);
  let prefill = $state<Prefill | null>(null);

  // Result viewer (the modal picks its renderer from tools/results/index.ts).
  let viewingRun = $state<ToolRun | null>(null);
  let showMethods = $state(false);

  // Per-run expanded console (run.id -> open?). The console renders run.logs.
  let openLogs = $state<Set<string>>(new Set());
  function toggleLogs(runId: string) {
    const next = new Set(openLogs);
    if (next.has(runId)) next.delete(runId); else next.add(runId);
    openLogs = next;
  }

  let pollHandle: number | null = null;

  onMount(async () => {
    try {
      [tools, runs] = await Promise.all([listToolRegistry(), listToolRuns(project.slug)]);
    } catch (e) {
      error = e instanceof Error ? e.message : 'load failed';
    }
    loading = false;
    startPolling();
  });

  onDestroy(() => {
    if (pollHandle !== null) clearInterval(pollHandle);
  });

  function startPolling() {
    pollHandle = window.setInterval(async () => {
      const hasActive = runs.some((r) => r.status === 'queued' || r.status === 'running');
      // Also refresh while any console is open, so logs of an active run keep
      // streaming; and keep refreshing briefly after completion so the final
      // log lines land. (Cheap: one request, single-user app.)
      const watchingLogs = openLogs.size > 0;
      if (!hasActive && !watchingLogs) return;
      try {
        runs = await listToolRuns(project.slug);
        // Keep the open viewer in sync with the freshest row.
        if (viewingRun) {
          const fresh = runs.find((r) => r.id === viewingRun!.id);
          if (fresh) viewingRun = fresh;
        }
      } catch {}
    }, 2000);
  }

  async function retry(run: ToolRun) {
    try {
      const newRun = await retryToolRun(project.slug, run.id);
      runs = [newRun, ...runs];
      // Open the new run's console so the user sees it start working.
      const next = new Set(openLogs);
      next.add(newRun.id);
      openLogs = next;
    } catch (e) {
      alert(e instanceof Error ? e.message : 'retry failed');
    }
  }

  function editAndRetry(run: ToolRun) {
    // Hand the failed run to the form, which restores its params (files must be re-picked).
    const tool = tools.find((t) => t.id === run.tool);
    if (!tool) {
      alert(`Tool "${run.tool}" is no longer in the registry.`);
      return;
    }
    prefill = { tool, run };
    pickerOpen = true;
  }

  function onRunCreated(run: ToolRun) {
    runs = [run, ...runs];
    pickerOpen = false;
    prefill = null;
  }

  async function remove(run: ToolRun) {
    if (!confirm(`Delete run "${run.label ?? run.tool}"?`)) return;
    try {
      await deleteToolRun(project.slug, run.id);
      runs = runs.filter((r) => r.id !== run.id);
    } catch (e) {
      alert(e instanceof Error ? e.message : 'delete failed');
    }
  }

  // ── Multi-select for jobs ─────────────────────────────────────
  let selectedRunIds = $state<Set<string>>(new Set());
  let bulkDeleting = $state(false);
  let bulkProgress = $state({ done: 0, total: 0 });

  function toggleRunSelected(id: string) {
    const next = new Set(selectedRunIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selectedRunIds = next;
  }

  function selectAllVisibleRuns() {
    selectedRunIds = new Set(runs.map((r) => r.id));
  }

  function clearRunSelection() {
    selectedRunIds = new Set();
  }

  async function bulkDeleteRuns() {
    const ids = Array.from(selectedRunIds);
    if (ids.length === 0) return;
    if (!confirm(
      `Delete ${ids.length} run${ids.length === 1 ? '' : 's'}? This cannot be undone.`
    )) return;
    bulkDeleting = true;
    bulkProgress = { done: 0, total: ids.length };
    const CONCURRENCY = 6;
    let cursor = 0;
    const failures: string[] = [];
    async function worker() {
      while (cursor < ids.length) {
        const idx = cursor++;
        const id = ids[idx];
        try {
          await deleteToolRun(project.slug, id);
        } catch {
          failures.push(id);
        }
        bulkProgress = { done: bulkProgress.done + 1, total: ids.length };
      }
    }
    await Promise.all(Array.from({ length: CONCURRENCY }, () => worker()));
    if (failures.length > 0) {
      alert(`${failures.length} delete${failures.length === 1 ? '' : 's'} failed.`);
    }
    selectedRunIds = new Set();
    bulkDeleting = false;
    // Refresh runs list
    runs = runs.filter((r) => !ids.includes(r.id) || failures.includes(r.id));
  }

  // ── Inline rename for jobs ────────────────────────────────────
  let renamingRunId = $state<string | null>(null);
  let runRenameDraft = $state('');

  function startRunRename(run: ToolRun) {
    renamingRunId = run.id;
    runRenameDraft = run.label ?? run.tool;
  }

  function cancelRunRename() {
    renamingRunId = null;
    runRenameDraft = '';
  }

  async function commitRunRename(run: ToolRun) {
    const newLabel = runRenameDraft.trim();
    if (!newLabel || newLabel === (run.label ?? run.tool)) {
      cancelRunRename();
      return;
    }
    try {
      await renameRun(project.slug, run.id, newLabel);
      runs = runs.map((r) => (r.id === run.id ? { ...r, label: newLabel } : r));
    } catch (e) {
      alert(e instanceof Error ? e.message : 'rename failed');
    }
    cancelRunRename();
  }

  // Svelte action: focus + select an input when it mounts.
  function focusOnMount(node: HTMLInputElement) {
    node.focus();
    node.select();
  }

  function openViewer(run: ToolRun) {
    viewingRun = run;
  }

  function statusColor(s: string): string {
    return s === 'done' ? '#5fa872'
      : s === 'failed' ? '#c93535'
      : s === 'running' ? '#e0b060'
      : 'var(--fg-dim)';
  }

  function relTime(iso: string): string {
    const d = new Date(iso).getTime();
    const diff = (Date.now() - d) / 1000;
    if (diff < 60) return `${Math.floor(diff)}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return new Date(iso).toLocaleDateString();
  }

  // Failed runs store the full traceback in `error`; show only the first line
  // inline (the actual message). The full traceback is in the Log console.
  function firstLine(s: string): string {
    const line = (s || '').split('\n').find((l) => l.trim()) ?? '';
    return line.length > 240 ? line.slice(0, 240) + '…' : line;
  }
</script>

<div class="tools-view">
  <div class="section-head">
    <h3 class="section-title">Tool runs · {runs.length}</h3>
    <div class="head-actions">
      <button onclick={() => (showMethods = true)} title="Auto-generated Methods section for this project's runs">
        Methods
      </button>
      {#if canEdit}
        <button onclick={() => { pickerOpen = !pickerOpen; prefill = null; }}>
          {pickerOpen ? 'Cancel' : '+ New run'}
        </button>
      {/if}
    </div>
  </div>

  {#if pickerOpen && canEdit}
    <NewRunForm {project} {tools} {prefill} oncreated={onRunCreated} />
  {/if}

  {#if error}<p class="error mono">{error}</p>{/if}

  {#if loading}
    <p class="dim">Loading runs…</p>
  {:else if runs.length === 0}
    <p class="dim">No runs yet. Click "+ New run" to start.</p>
  {:else}
    {#if canEdit}
      <div class="bulk-bar">
        <label class="bulk-check mono small">
          <input
            type="checkbox"
            checked={selectedRunIds.size > 0 && selectedRunIds.size === runs.length}
            indeterminate={selectedRunIds.size > 0 && selectedRunIds.size < runs.length}
            onchange={(e) => {
              if ((e.target as HTMLInputElement).checked) selectAllVisibleRuns();
              else clearRunSelection();
            }}
          />
          {#if selectedRunIds.size === 0}
            select runs for bulk actions
          {:else}
            {selectedRunIds.size} selected
          {/if}
        </label>
        {#if selectedRunIds.size > 0}
          <div class="bulk-actions">
            {#if bulkDeleting}
              <span class="mono small dim">deleting {bulkProgress.done}/{bulkProgress.total}…</span>
            {:else}
              <button class="mini danger" onclick={bulkDeleteRuns}>Delete {selectedRunIds.size}</button>
              <button class="mini" onclick={clearRunSelection}>Clear</button>
            {/if}
          </div>
        {/if}
      </div>
    {/if}
    <ul class="run-list">
      {#each runs as run (run.id)}
        <li class="run-card" class:selected={selectedRunIds.has(run.id)}>
          <div class="run-head">
            {#if canEdit}
              <input
                type="checkbox"
                class="row-check"
                checked={selectedRunIds.has(run.id)}
                onchange={() => toggleRunSelected(run.id)}
                aria-label="select run"
              />
            {/if}
            <div class="run-info">
              <div class="run-name">
                <span class="tool-pill mono">{run.tool}</span>
                {#if renamingRunId === run.id}
                  <input
                    type="text"
                    class="rename-input mono"
                    bind:value={runRenameDraft}
                    onkeydown={(e) => {
                      if (e.key === 'Enter') commitRunRename(run);
                      else if (e.key === 'Escape') cancelRunRename();
                    }}
                    onblur={() => commitRunRename(run)}
                    use:focusOnMount
                  />
                {:else}
                  <span
                    class="run-label"
                    ondblclick={() => canEdit && startRunRename(run)}
                    title={canEdit ? 'Double-click to rename' : ''}
                  >{run.label ?? run.tool}</span>
                {/if}
              </div>
              <div class="run-meta mono dim">
                {relTime(run.created_at)}
                · <span style:color={statusColor(run.status)}>{run.status}</span>
                {#if run.status === 'running'}· {run.progress}%{/if}
                {#if run.result?.output_file_ids?.length}
                  · saved {run.result.output_file_ids.length} file{run.result.output_file_ids.length > 1 ? 's' : ''}
                {/if}
              </div>
            </div>
            <div class="run-actions">
              {#if run.status === 'done'}
                <button class="mini" onclick={() => openViewer(run)}>View</button>
              {/if}
              {#if (run.logs && run.logs.length) || run.status === 'running' || run.status === 'queued'}
                <button
                  class="mini"
                  class:active={openLogs.has(run.id)}
                  onclick={() => toggleLogs(run.id)}
                  title="Show the live run log"
                >{openLogs.has(run.id) ? 'Hide log' : 'Log'}</button>
              {/if}
              {#if canEdit && run.status === 'failed'}
                <button class="mini" onclick={() => retry(run)} title="Re-run identically">Retry</button>
                <button class="mini" onclick={() => editAndRetry(run)} title="Edit params and re-run">Edit…</button>
              {/if}
              {#if canEdit && (run.status === 'done' || run.status === 'failed')}
                <button class="mini danger" onclick={() => remove(run)}>×</button>
              {/if}
            </div>
          </div>

          {#if run.status === 'running' || run.status === 'queued'}
            <div class="progress-bar">
              <div class="progress-fill" style:width="{run.progress}%"></div>
            </div>
          {/if}

          {#if run.status === 'failed' && run.error}
            <p class="error mono small">{firstLine(run.error)}</p>
          {/if}

          {#if openLogs.has(run.id)}
            <LogConsole logs={run.logs ?? ''} status={run.status} />
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</div>

{#if showMethods}
  <MethodsDialog projectSlug={project.slug} onclose={() => (showMethods = false)} />
{/if}

{#if viewingRun}
  <ResultModal run={viewingRun} projectSlug={project.slug} onclose={() => (viewingRun = null)} />
{/if}

<style>
  .section-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-bottom: 1rem;
    padding-bottom: 0.5rem;
    border-bottom: 1px solid var(--border);
  }
  .head-actions { display: flex; gap: 0.4rem; }
  .section-title {
    font-family: var(--font-mono);
    font-weight: 500;
    font-size: 0.76rem;
    text-transform: uppercase;
    letter-spacing: 0.22em;
    color: var(--fg-dim);
    margin: 0;
  }

  
  
  
  
  
  

  
  
  

  
  
  
  

  

  .run-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 0.5rem; }
  .run-card {
    padding: 0.7rem 0.9rem;
    background: var(--bg-raised);
    border: 1px solid var(--border);
  }
  .run-card.selected {
    border-color: var(--accent);
    background: var(--accent-dim);
  }
  .row-check {
    flex-shrink: 0;
    margin: 0.3rem 0.3rem 0 0;
    cursor: pointer;
  }
  .bulk-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0.5rem 0.7rem;
    margin-bottom: 0.5rem;
    background: var(--bg-inset);
    border: 1px solid var(--border);
  }
  .bulk-check {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    color: var(--fg-muted);
    cursor: pointer;
  }
  .bulk-actions { display: flex; gap: 0.3rem; align-items: center; }

  .run-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 0.5rem; }
  .run-info { min-width: 0; flex: 1; }
  .run-name {
    display: flex; align-items: center; gap: 0.5rem;
    font-size: 0.95rem;
  }
  .tool-pill {
    font-size: 0.76rem;
    text-transform: uppercase;
    letter-spacing: 0.16em;
    padding: 0.15rem 0.5rem;
    background: var(--accent-dim);
    color: var(--accent);
    border: 1px solid var(--accent-dim);
  }
  .run-label {
    font-family: var(--font-display);
    cursor: text;
    user-select: text;
  }
  .run-label:hover { color: var(--accent); }
  .rename-input {
    padding: 0.18rem 0.4rem;
    background: var(--bg-base);
    border: 1px solid var(--accent);
    color: var(--fg);
    font-size: 0.9rem;
    font-family: var(--font-display);
    min-width: 12rem;
  }
  .rename-input:focus { outline: none; }
  .run-meta { font-size: 0.76rem; margin-top: 0.2rem; }

  .run-actions { display: flex; gap: 0.3rem; }
  .mini {
    padding: 0.18rem 0.55rem;
    font-size: 0.76rem;
    background: transparent;
    border: 1px solid var(--border);
    color: var(--fg-muted);
  }
  .mini:hover { color: var(--accent); border-color: var(--accent); }
            .mini.active { color: var(--accent); border-color: var(--accent); background: var(--accent-dim); }
  .mini.danger:hover { color: #c93535; border-color: #c93535; }

  .progress-bar {
    margin-top: 0.5rem;
    height: 3px;
    background: var(--border);
  }
  .progress-fill {
    height: 100%;
    background: var(--accent);
    transition: width 0.3s;
  }

  .error { color: #c93535; margin: 0.5rem 0 0; }
  .small { font-size: 0.78rem; }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
  .dim { color: var(--fg-dim); }

                                      </style>
