/**
 * Registry: tool id → component that renders that tool's result in the viewer modal.
 *
 * Adding a result view for a new tool:
 *   1. Create `MyToolResult.svelte` here (props: `ResultProps` → `{ run, projectSlug }`;
 *      wrap summary-style output in `<ResultCard>`).
 *   2. Add one line to `RENDERERS` below.
 * Tools without an entry (or whose run has no usable result) fall back to `RawResult`.
 */
import type { Component } from 'svelte';
import type { ToolRun } from '$lib/api';
import type { ResultProps } from './types';

import AlphafoldResult from './AlphafoldResult.svelte';
import AnnotateGeneResult from './AnnotateGeneResult.svelte';
import BlastResult from './BlastResult.svelte';
import ColabfoldResult from './ColabfoldResult.svelte';
import CutadaptResult from './CutadaptResult.svelte';
import FastqcResult from './FastqcResult.svelte';
import HyphyResult from './HyphyResult.svelte';
import IqtreeResult from './IqtreeResult.svelte';
import MafftResult from './MafftResult.svelte';
import MhcxgraphResult from './MhcxgraphResult.svelte';
import NcbiAssemblyResult from './NcbiAssemblyResult.svelte';
import PopstatsResult from './PopstatsResult.svelte';
import RawResult from './RawResult.svelte';
import RegionExtractResult from './RegionExtractResult.svelte';
import StructAlignResult from './StructAlignResult.svelte';
import TranslateDnaResult from './TranslateDnaResult.svelte';

export type { ResultProps } from './types';

interface Renderer {
  component: Component<ResultProps>;
  /** Whether this renderer can show `run`. Defaults to "the run has a result". */
  canRender?: (run: ToolRun) => boolean;
}

const hasResult = (run: ToolRun) => !!run.result;
const always = () => true;

const RENDERERS: Record<string, Renderer> = {
  fastqc: { component: FastqcResult },
  mafft: { component: MafftResult, canRender: always }, // loads its own output file
  struct_align: { component: StructAlignResult, canRender: always },
  iqtree: { component: IqtreeResult, canRender: (run) => !!run.result?.newick },
  popstats: { component: PopstatsResult },
  blast: { component: BlastResult },
  ncbi_fetch_assembly: { component: NcbiAssemblyResult },
  region_extract: { component: RegionExtractResult },
  alphafold_fetch: { component: AlphafoldResult },
  annotate_gene: { component: AnnotateGeneResult },
  annotate_gene_miniprot: { component: AnnotateGeneResult },
  translate_dna: { component: TranslateDnaResult },
  colabfold: { component: ColabfoldResult },
  hyphy_selection: { component: HyphyResult },
  mhcxgraph: { component: MhcxgraphResult },
  cutadapt: { component: CutadaptResult },
};

/** Pick the component that renders `run`'s result. */
export function resolveResultRenderer(run: ToolRun): Component<ResultProps> {
  const entry = RENDERERS[run.tool];
  return entry && (entry.canRender ?? hasResult)(run) ? entry.component : RawResult;
}
