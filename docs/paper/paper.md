<!--
  DRAFT — structure and verified claims only. Everything marked TODO needs the authors'
  data or a decision. Do not fill TODOs with numbers that were not produced by the
  platform. Target venue suggestions: Bioinformatics (Application Note), NAR Web Server
  issue, or JOSS (software paper). Page/word limits differ — check the venue.
-->

# Sentinel Bio: a provenance-tracked collaborative workspace for comparative genomics

**Authors:** Alice Moraes Linck (first author; ORCID [0009-0005-3812-5284](https://orcid.org/0009-0005-3812-5284)), other authors TODO · **Affiliation:** TODO · **Contact:** TODO

## Abstract

Comparative genomics of non-model organisms is typically assembled from ad-hoc scripts
and desktop tools whose versions, parameters and intermediate files are rarely recorded
in a way a collaborator — or a reviewer — can audit. Sentinel Bio is a self-hostable web
workspace that organises species, genes of interest and analyses into shared projects
with owner/editor/viewer roles. It wraps standard tools for retrieval, annotation,
alignment, phylogeny, selection analysis and structural comparison behind a uniform,
extensible interface; records, for every run, the software versions, parameter and input
checksums and platform; and generates a Methods section from those records. A suite of
known-answer benchmarks validates the platform's own analyses. TODO: one sentence on the
case study and its headline result. *Availability:* TODO URL, license, DOI.

## 1 Introduction

Reproducibility in computational biology is limited less by the availability of tools
than by the bookkeeping around them: which version produced this alignment, with which
parameters, from which input file? Workflow managers address execution at scale but
require users to author workflows; desktop applications are interactive but are
single-user and keep provenance implicit. TODO (related work — verify each claim against
current documentation before submission): position against workflow systems (e.g.
Galaxy, Nextflow, Snakemake), interactive alignment/phylogeny suites, and
lab-notebook/electronic-lab-notebook platforms. The gap addressed here is a
*project-centred* workspace where the unit of work is a biological question, tools are
interchangeable building blocks, and provenance is a by-product rather than an
afterthought.

## 2 Implementation

**Architecture.** A SvelteKit front end talks to a FastAPI service backed by Supabase
(Postgres + authentication). Long-running analyses execute in worker processes that claim
queued rows from the database with an optimistic update, so workers scale horizontally
without a message broker (Fig. 1; `docs/ARCHITECTURE.md`).

**Projects and access control.** A project groups species, targets (genes/regions of
interest), a workflow plan, notes, files and tool runs. Three roles — owner, editor,
viewer — are resolved by a single function used by every endpoint, and the resolved role
is returned to the client so the interface offers exactly the actions the API accepts.
Public and unlisted visibility allow read-only sharing.

**Extensible tool registry.** A tool is one Python module that declares its parameters,
input kind, category, wrapped executables and citations and provides an asynchronous
`run`. Modules are auto-discovered. Result views are likewise pluggable: one component
and one registry entry per tool, with a generic JSON fallback. Currently bundled
(21 tools; TODO re-count at submission): sequence QC and trimming (FastQC, cutadapt),
data retrieval (NCBI assemblies, AlphaFold DB, region extraction), search and annotation
(BLAST, Exonerate, miniprot, Liftoff, clade-scoped homolog retrieval), alignment and
phylogeny (MAFFT, IQ-TREE 2, population statistics), conservation and selection
(per-region diversity, position mapping through alignments, HyPhy FEL/MEME), and
structure (US-align-based superposition, ColabFold, MHCXGraph).

**Provenance.** On every run the worker records the version string of each declared
executable (probed at run time), the versions of declared Python packages, the SHA-256 of
the canonicalised parameters, the name and SHA-256 of each input file, and the platform.
Records are stored with the result. *Methods generator:* a pure function renders the
recorded runs of a project — software and versions, non-default parameters, input
checksums, references — as Markdown; because it reads what was recorded, the text remains
correct after servers are upgraded.

## 3 Validation

Known-answer tests (`backend/tests/benchmarks/`) assert hand-derived values on small
inputs: position mapping across gapped alignment columns (a reference residue's position
must shift by the number of insertions in each other sequence); per-region and whole-
alignment conservation, pairwise identity and entropy; segregating sites and nucleotide
diversity; ORF detection; and, where the program is installed, invariants of MAFFT output
(the alignment is rectangular and never alters residues). As of this draft all pass
(TODO: re-run and report the final count and platform).

TODO (strongest addition): a **concordance benchmark** — run the platform's alignment →
tree → selection chain on a published dataset with known results and report agreement
with the original publication.

## 4 Case study

The platform was first used for TODO (the creator's undergraduate project: a comparative
analysis of cancer-gene hotspots across marine mammal species). TODO — authors to supply,
from runs actually performed in the platform and exported with the Methods generator:
dataset (taxa, accessions), the analysis chain, one or two figures (e.g. conservation of
hotspot residues across species; per-domain diversity), and the principal finding. Report
effort saved or errors avoided only if measured.

## 5 Discussion and limitations

- Access control is enforced in application code with a service-role key; database
  row-level security is not the enforcement layer.
- Provenance records software and input identity but not the *database release* queried
  (e.g. the NCBI snapshot date); remote services (NCBI, AlphaFold DB, remote BLAST) are
  therefore reproducible only up to their own versioning.
- Execution is single-node; there is no cluster scheduler integration.
- Outputs are stored on local disk rather than object storage.
- No usability study has been performed (TODO if claimed).

## 6 Availability

Source: TODO. License: **TODO — none is currently declared in the repository; choose one
before release.** Documentation: `README.md`, `SETUP.md`, `docs/ARCHITECTURE.md`.
Archive a release with a DOI (e.g. via Zenodo) and add `CITATION.cff`.

## Figures (planned)

1. Architecture and tool-run lifecycle (`docs/ARCHITECTURE.md` diagram).
2. Screenshot: project page with the tool picker grouped by category and the Methods dialog.
3. Case-study figure(s) (TODO).

## References

Software cited by the platform's Methods generator (verify formatting for the target
journal):

- Altschul SF et al. (1990) Basic local alignment search tool. J Mol Biol 215:403-410.
- Camacho C et al. (2009) BLAST+: architecture and applications. BMC Bioinformatics 10:421.
- Cock PJA et al. (2009) Biopython. Bioinformatics 25:1422-1423.
- Danecek P et al. (2021) Twelve years of SAMtools and BCFtools. GigaScience 10:giab008.
- Katoh K, Standley DM (2013) MAFFT multiple sequence alignment software version 7. Mol Biol Evol 30:772-780.
- Kosakovsky Pond SL et al. (2020) HyPhy 2.5. Mol Biol Evol 37:295-299.
- Li H (2023) Protein-to-genome alignment with miniprot. Bioinformatics 39:btad014.
- Martin M (2011) Cutadapt removes adapter sequences from high-throughput sequencing reads. EMBnet.journal 17:10-12.
- Minh BQ et al. (2020) IQ-TREE 2. Mol Biol Evol 37:1530-1534.
- Mirdita M et al. (2022) ColabFold. Nat Methods 19:679-682.
- Shumate A, Salzberg SL (2021) Liftoff. Bioinformatics 37:1639-1643.
- Slater GSC, Birney E (2005) BMC Bioinformatics 6:31.
- Sukumaran J, Holder MT (2010) DendroPy. Bioinformatics 26:1569-1571.
- Varadi M et al. (2022) AlphaFold Protein Structure Database. Nucleic Acids Res 50:D439-D444.
- Zhang C et al. (2022) US-align. Nat Methods 19:1109-1115.
