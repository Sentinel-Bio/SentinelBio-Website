"""Registry of available bioinformatics tools.

Adding a tool
-------------
Drop a module into ``app/tools/`` that calls ``register(ToolDef(...))`` at import
time (see ``mafft.py`` for the smallest complete example). That's it — modules are
auto-discovered on first use, there is no import list to maintain. Modules whose
filename starts with ``_`` are helpers and are skipped.

Each tool has:
  - id: short string used in tool_runs.tool
  - label: human-friendly name
  - description: shown in the picker
  - input_kind: which input widget the UI shows
  - params: parameter definitions for the picker UI (``ParamDef``)
  - run: ``async def run(inputs, params, project_id[, log])`` → result dict.
    Declare a ``log`` keyword to receive the live job logger; tools that don't
    declare it keep working unchanged.
"""
from __future__ import annotations

import importlib
import inspect
import pkgutil
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ParamDef:
    name: str
    type: str   # 'int' | 'float' | 'string' | 'enum' | 'bool' | 'text_long'
                # | 'project_file' | 'project_file_fasta' | 'project_files_multi'
    label: str
    default: Any = None
    min: float | None = None
    max: float | None = None
    options: list[str] | None = None  # for enum
    help: str = ""
    # For project_files_multi / project_file param types:
    kind: str | None = None       # comma-separated mime_hints (e.g. 'pdb,cif')
    category: str | None = None   # category filter


@dataclass
class ToolDef:
    id: str
    label: str
    description: str
    input_kind: str  # 'fastq_upload' | 'fasta_upload' | 'aligned_fasta' | 'multi_fasta' | 'none'
    inputs: dict[str, Any] = field(default_factory=dict)  # extra info, deprecated mostly
    params: list[ParamDef] = field(default_factory=list)
    run: Callable[..., Awaitable[dict[str, Any]]] = None  # type: ignore
    # Grouping in the picker (free text; tools sharing a string share a section).
    category: str = "Other"
    # External programs this tool shells out to; their versions are recorded in each
    # run's provenance. "a|b" means "either binary" (e.g. "USalign|TMalign").
    executables: tuple[str, ...] = ()
    # Python distributions whose versions matter for reproducibility.
    packages: tuple[str, ...] = ()
    # Short references for the auto-generated Methods section.
    citations: tuple[str, ...] = ()

    @property
    def accepts_log(self) -> bool:
        """True if ``run`` declares a ``log`` parameter (live console support)."""
        try:
            return "log" in inspect.signature(self.run).parameters
        except (TypeError, ValueError):
            return False

    def to_public_dict(self) -> dict[str, Any]:
        """JSON shape served to the frontend picker (everything except ``run``)."""
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "input_kind": self.input_kind,
            "category": self.category,
            "inputs": self.inputs,
            "params": [asdict(p) for p in self.params],
        }


# Preferred display order in the picker. Tools not listed here (e.g. a newly added
# one) are appended after these, in discovery (alphabetical-by-module) order.
DISPLAY_ORDER: tuple[str, ...] = (
    "fastqc", "cutadapt", "mafft", "iqtree", "popstats", "region_extract", "blast",
    "ncbi_fetch_assembly", "alphafold_fetch", "annotate_gene", "colabfold",
    "hyphy_selection", "mhcxgraph", "translate_dna", "annotate_gene_miniprot",
    "annotate_gene_liftoff", "mutation_map", "struct_align", "domain_diversity",
    "cancer_hotspots", "family_gene_pipeline",
)

_REGISTRY: dict[str, ToolDef] = {}
_loaded = False


def register(tool: ToolDef) -> None:
    existing = _REGISTRY.get(tool.id)
    if existing is not None and existing.run is not tool.run:
        raise ValueError(f"duplicate tool id registered: {tool.id!r}")
    _REGISTRY[tool.id] = tool


def _discover() -> None:
    """Import every public module in ``app.tools`` so each can ``register()`` itself."""
    global _loaded
    if _loaded:
        return
    _loaded = True  # set first: tool modules import this module while we iterate
    package = importlib.import_module("app.tools")
    for mod in pkgutil.iter_modules(package.__path__):
        if mod.name.startswith("_") or mod.name == "registry":
            continue
        importlib.import_module(f"app.tools.{mod.name}")


def all_tools() -> list[ToolDef]:
    """All registered tools in display order."""
    _discover()
    rank = {tool_id: i for i, tool_id in enumerate(DISPLAY_ORDER)}
    return sorted(_REGISTRY.values(), key=lambda t: rank.get(t.id, len(rank)))


def get_tool(tool_id: str) -> ToolDef | None:
    _discover()
    return _REGISTRY.get(tool_id)


def list_tools() -> list[dict[str, Any]]:
    return [t.to_public_dict() for t in all_tools()]
