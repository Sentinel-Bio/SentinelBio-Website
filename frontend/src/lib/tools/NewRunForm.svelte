<!--
  "New run" form: pick a tool (grouped by category), fill its inputs and parameters,
  submit. Owns all form state; the parent only supplies the tool list and reacts to
  `oncreated`. To pre-fill from an earlier run ("Edit and retry") pass `prefill`.
-->
<script module lang="ts">
  import type { ToolDef, ToolRun } from '$lib/api';
  export interface Prefill {
    tool: ToolDef;
    run: ToolRun;
  }
</script>

<script lang="ts">
  import {
    createToolRun, createToolRunWithUpload,
    type Project,
  } from '$lib/api';
  import ToolParamsForm from '$lib/ToolParamsForm.svelte';
  import FastaMultiPicker, { type SelectedFile } from '$lib/FastaMultiPicker.svelte';

  interface Props {
    project: Project;
    tools: ToolDef[];
    /** When set, jump straight to the form for `prefill.tool` with the run's params. */
    prefill?: Prefill | null;
    oncreated: (run: ToolRun) => void;
  }
  let { project, tools, prefill = null, oncreated }: Props = $props();

  let selectedTool = $state<ToolDef | null>(null);
  let runLabel = $state('');
  let selectedSpeciesId = $state<string | null>(null);
  let selectedFile = $state<File | null>(null);
  let multiSelected = $state<SelectedFile[]>([]);
  let paramValues = $state<Record<string, any>>({});
  let submitting = $state(false);
  let error = $state<string | null>(null);

  /** Tools grouped by `category`, in first-seen order (the backend orders them). */
  const categories = $derived.by(() => {
    const groups = new Map<string, ToolDef[]>();
    for (const t of tools) {
      const key = t.category || 'Other';
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(t);
    }
    return [...groups].map(([name, list]) => ({ name, tools: list }));
  });

  // Apply a prefill once when it is handed in (Edit-and-retry). File selections can't
  // always be reconstructed, so params are restored and the user re-picks files.
  let appliedPrefill: Prefill | null = null;
  $effect(() => {
    if (!prefill || prefill === appliedPrefill) return;
    appliedPrefill = prefill;
    const { tool, run } = prefill;
    selectedTool = tool;
    const merged: Record<string, any> = {};
    for (const p of tool.params) merged[p.name] = p.default;
    Object.assign(merged, run.params ?? {});
    paramValues = merged;
    runLabel = (run.label ?? '').replace(/ \(retry\)$/, '') + ' (edited)';
    multiSelected = (run.inputs?.source_files as SelectedFile[] | undefined) ?? [];
    if (!multiSelected.length && run.inputs?.source_file) {
      multiSelected = [run.inputs.source_file as SelectedFile];
    }
    selectedFile = null;
    selectedSpeciesId = (run.inputs?.species_id as string | undefined) ?? null;
    error = null;
  });

  function reset() {
    selectedTool = null;
    selectedFile = null;
    selectedSpeciesId = null;
    runLabel = '';
    paramValues = {};
    multiSelected = [];
  }

  function selectTool(t: ToolDef) {
    selectedTool = t;
    const defaults: Record<string, any> = {};
    for (const p of t.params) defaults[p.name] = p.default;
    paramValues = defaults;
    multiSelected = [];
    selectedFile = null;
    selectedSpeciesId = null;
    error = null;
  }

  async function submit() {
    if (!selectedTool) return;
    submitting = true;
    error = null;
    try {
      let newRun: ToolRun;

      switch (selectedTool.input_kind) {
        case 'fastq_upload':
        case 'fasta_upload': {
          if (!selectedFile) throw new Error('Select a file');
          newRun = await createToolRunWithUpload(project.slug, {
            tool: selectedTool.id,
            label: runLabel || selectedFile.name,
            file: selectedFile,
            species_id: selectedSpeciesId ?? undefined,
            params: paramValues,
          });
          break;
        }

        case 'multi_fasta': {
          if (multiSelected.length < 2) {
            throw new Error(`${selectedTool.label} needs at least 2 FASTA files`);
          }
          newRun = await createToolRun(project.slug, {
            tool: selectedTool.id,
            label: runLabel || `${selectedTool.id}: ${multiSelected.length} files`,
            inputs: {
              file_ids: multiSelected.map((f) => f.id),
              source_files: multiSelected,
            },
            params: paramValues,
          });
          break;
        }

        case 'aligned_fasta': {
          if (multiSelected.length !== 1) {
            throw new Error(`${selectedTool.label} needs exactly 1 aligned FASTA file`);
          }
          newRun = await createToolRun(project.slug, {
            tool: selectedTool.id,
            label: runLabel || `${selectedTool.id}: ${multiSelected[0].name}`,
            inputs: {
              file_ids: [multiSelected[0].id],
              source_file: multiSelected[0],
            },
            params: paramValues,
          });
          break;
        }

        case 'none':
        default: {
          newRun = await createToolRun(project.slug, {
            tool: selectedTool.id,
            label: runLabel || selectedTool.label,
            inputs: {},
            params: paramValues,
          });
        }
      }

      reset();
      oncreated(newRun);
    } catch (e) {
      error = e instanceof Error ? e.message : 'submit failed';
    }
    submitting = false;
  }
</script>

<div class="picker">
  {#if !selectedTool}
    <p class="dim mono small">Pick a tool:</p>
    {#each categories as cat (cat.name)}
      <h4 class="cat-head mono dim">{cat.name}</h4>
      <div class="tool-grid">
        {#each cat.tools as t (t.id)}
          <button class="tool-card" onclick={() => selectTool(t)}>
            <div class="tool-name mono">{t.label}</div>
            <div class="tool-desc dim">{t.description}</div>
          </button>
        {/each}
      </div>
    {/each}
  {:else}
    <div class="picker-form">
      <div class="picker-head">
        <div>
          <span class="mono dim">tool:</span>
          <span class="accent">{selectedTool.label}</span>
        </div>
        <button class="mini" onclick={() => (selectedTool = null)}>Change</button>
      </div>

      <div class="field">
        <label>Label (optional)</label>
        <input type="text" bind:value={runLabel} placeholder="e.g. Gene X alignment, round 2" />
      </div>

      {#if selectedTool.input_kind === 'fastq_upload' || selectedTool.input_kind === 'fasta_upload'}
        <div class="field">
          <label>{selectedTool.input_kind === 'fastq_upload' ? 'FASTQ file' : 'FASTA file'}</label>
          <input
            type="file"
            accept={selectedTool.input_kind === 'fastq_upload'
              ? '.fastq,.fq,.fastq.gz,.fq.gz,.gz'
              : '.fasta,.fa,.fna,.faa,.txt'}
            onchange={(e) => {
              selectedFile = (e.target as HTMLInputElement).files?.[0] ?? null;
            }}
          />
          {#if selectedFile}
            <p class="mono dim small">
              {selectedFile.name} · {(selectedFile.size / 1024 / 1024).toFixed(2)} MB
            </p>
          {/if}
        </div>

        {#if (project.species?.length ?? 0) > 0}
          <div class="field">
            <label>Link to species (optional)</label>
            <select bind:value={selectedSpeciesId}>
              <option value={null}>— none —</option>
              {#each (project.species ?? []) as s}
                <option value={s.id}>{s.scientific_name}</option>
              {/each}
            </select>
          </div>
        {/if}

      {:else if selectedTool.input_kind === 'multi_fasta'}
        <FastaMultiPicker
          {project}
          onchange={(s) => (multiSelected = s)}
        />
        {#if multiSelected.length > 0 && multiSelected.length < 2}
          <p class="error mono small">{selectedTool.label} needs at least 2 FASTA files.</p>
        {/if}

      {:else if selectedTool.input_kind === 'aligned_fasta'}
        <FastaMultiPicker
          {project}
          onchange={(s) => (multiSelected = s)}
        />
        {#if multiSelected.length === 0}
          <p class="dim mono small">
            Select 1 <strong>aligned</strong> FASTA. Run MAFFT first if you only have
            single-sequence files.
          </p>
        {:else if multiSelected.length > 1}
          <p class="error mono small">Select exactly 1 file.</p>
        {/if}

      {:else if selectedTool.input_kind === 'none'}
        <p class="dim mono small">No input file needed.</p>
      {/if}

      <ToolParamsForm
        params={selectedTool.params}
        values={paramValues}
        onchange={(v) => (paramValues = v)}
        projectSlug={project.slug}
      />

      {#if error}<p class="error mono">{error}</p>{/if}

      <div class="actions">
        <button onclick={() => (selectedTool = null)}>Back</button>
        <button class="primary" onclick={submit} disabled={submitting}>
          {submitting ? 'submitting…' : 'Run'}
        </button>
      </div>
    </div>
  {/if}
</div>

<style>
  .picker {
    padding: 1rem;
    background: var(--bg-inset);
    border: 1px solid var(--border);
    margin-bottom: 1rem;
  }
  .tool-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 0.5rem;
    margin-top: 0.5rem;
  }
  .tool-card {
    text-align: left;
    padding: 0.7rem 0.8rem;
    background: var(--bg-base);
    border: 1px solid var(--border);
    color: var(--fg);
    cursor: pointer;
  }
  .tool-card:hover { border-color: var(--accent); }
  .tool-name { font-size: 0.95rem; color: var(--accent); margin-bottom: 0.3rem; }
  .tool-desc { font-size: 0.78rem; line-height: 1.4; }
  .picker-form { display: flex; flex-direction: column; gap: 0.7rem; }
  .picker-head {
    display: flex; justify-content: space-between; align-items: center;
    padding-bottom: 0.5rem; border-bottom: 1px solid var(--border);
  }
  .accent { color: var(--accent); }
  .field { display: flex; flex-direction: column; gap: 0.3rem; }
  .field label {
    font-family: var(--font-mono);
    font-weight: 500;
    font-size: 0.76rem;
    text-transform: uppercase;
    letter-spacing: 0.16em;
    color: var(--fg-dim);
  }
  .field input, .field select {
    padding: 0.45rem 0.6rem;
    background: var(--bg-base);
    border: 1px solid var(--border-strong);
    color: var(--fg);
    font-family: var(--font-body);
    font-size: 0.9rem;
  }
  .field input:focus, .field select:focus {
    outline: none;
    border-color: var(--accent);
  }
  .actions { display: flex; gap: 0.5rem; justify-content: flex-end; }
  .mini {
    padding: 0.18rem 0.55rem;
    font-size: 0.76rem;
    background: transparent;
    border: 1px solid var(--border);
    color: var(--fg-muted);
  }
  .mini:hover { color: var(--accent); border-color: var(--accent); }
  .error { color: #c93535; margin: 0.5rem 0 0; }
  .small { font-size: 0.78rem; }
  .mono { font-family: var(--font-mono);
    font-weight: 500; }
  .dim { color: var(--fg-dim); }
  .cat-head { margin: 1rem 0 0.2rem; font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.18em; font-weight: normal; }
  .cat-head:first-of-type { margin-top: 0.3rem; }
</style>
