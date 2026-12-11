"""Fill the tree of life from NCBI Taxonomy in bulk, using very little disk.

    uv run python -m app.bulk_import 40674 --dry-run      # Mammalia: what would be added?
    uv run python -m app.bulk_import 40674                # do it

Why this is cheap
-----------------
* **What is stored**: only identity and lineage — TaxID, scientific/common name, rank, the
  rank→name map and the lineage with TaxIDs (~1.7 KB a row, compressed by Postgres). Wikipedia text,
  images, genome assemblies and sequences are *not* stored: the info window fetches descriptions
  on demand (and caches them in memory) and images are linked, not downloaded.
* **How it is fetched**: one search + 500-taxon EFetch POSTs (see ``sources/ncbi/bulk.py``);
  how it is written: 500-row bulk POSTs to PostgREST that *skip* rows already present, so existing
  curated rows (descriptions, images, assemblies) are never overwritten and re-runs are safe.
* **Disk guard**: before writing, the size of the job is estimated and the free space of the
  disk is checked against a floor; while it runs, the free space it consumed is capped.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.db import select_all
from app.sources.ncbi import bulk
from app.supabase_client import service_client

ROW_BYTES = 2600  # ~1.7 KB measured per row on disk, plus index overhead, rounded up
INSERT_BATCH = 500
GIB = 1024**3


class DiskBudgetError(RuntimeError):
    """Raised when a job would (or did) use more disk than it is allowed to."""


@dataclass
class DiskBudget:
    """Keeps a job from eating the disk.

    * ``floor_gb`` — the free space the owner wants to keep. A job that would push free space
      below it is refused ... unless it is tiny (``tiny_mb``), because refusing a few megabytes
      would not protect anything when the disk is already below the floor.
    * ``growth_mb`` — hard cap on how much free space one run may consume, checked as it goes.
    """

    path: str = "/"
    floor_gb: float = 100.0
    growth_mb: float = 300.0
    tiny_mb: float = 100.0
    start_free: int = field(default=0, init=False)

    def free(self) -> int:
        return shutil.disk_usage(self.path).free

    def begin(self, estimated_mb: float) -> None:
        self.start_free = self.free()
        if estimated_mb > self.growth_mb:
            raise DiskBudgetError(
                f"estimated {estimated_mb:.0f} MB exceeds the {self.growth_mb:.0f} MB budget for one run"
            )
        after_gb = (self.start_free - estimated_mb * 1e6) / GIB
        if after_gb < self.floor_gb and estimated_mb > self.tiny_mb:
            raise DiskBudgetError(
                f"would leave {after_gb:.0f} GB free, below the {self.floor_gb:.0f} GB floor"
            )

    def check(self) -> None:
        used_mb = (self.start_free - self.free()) / 1e6
        if used_mb > self.growth_mb:
            raise DiskBudgetError(f"run used {used_mb:.0f} MB of free space (budget {self.growth_mb:.0f} MB)")


def to_row(taxon: dict[str, Any]) -> dict[str, Any]:
    """The compact row we keep per taxon (same shape the single-taxon fetch writes)."""
    return {
        "ncbi_tax_id": taxon["taxid"],
        "scientific_name": taxon["scientific_name"],
        "common_name": taxon.get("common_name"),
        "rank": taxon.get("rank") or None,
        "taxonomy": taxon.get("taxonomy_map") or {},
        "data": {
            "lineage": taxon.get("lineage") or [],
            "common_names": taxon.get("common_names") or [],
            "division": taxon.get("division"),
            "genetic_code": taxon.get("genetic_code"),
            "source": "ncbi-bulk",
        },
        "updated_at": datetime.now(UTC).isoformat(),
    }


def run_bulk_fetch(
    root_taxid: int,
    *,
    rank: str = "species",
    exclude_placeholders: bool = True,
    max_new: int = 20_000,
    dry_run: bool = False,
    budget: DiskBudget | None = None,
    progress: Callable[[int, int, dict[str, Any]], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    client: Any = None,
) -> dict[str, Any]:
    client = client or service_client()
    budget = budget or DiskBudget()

    ids = bulk.search_taxids(f"txid{root_taxid}[Subtree] AND {rank}[Rank]")
    existing = {
        r["ncbi_tax_id"]
        for r in select_all(
            lambda a, b: client.table("species").select("ncbi_tax_id").order("ncbi_tax_id").range(a, b)
        )
    }
    todo = [t for t in ids if t not in existing][:max_new]
    est_mb = len(todo) * ROW_BYTES / 1e6
    stats: dict[str, Any] = {
        "found_at_ncbi": len(ids), "already_stored": len(ids) - len([t for t in ids if t not in existing]),
        "to_fetch": len(todo), "estimated_mb": round(est_mb, 2),
        "inserted": 0, "skipped_placeholders": 0, "failed_batches": 0,
        "disk_free_gb_before": round(budget.free() / GIB, 1),
    }
    if dry_run or not todo:
        return {**stats, "dry_run": dry_run}

    budget.begin(est_mb)
    done = 0
    try:
        for batch in bulk.fetch_taxa(todo):
            done += len(batch)
            rows = []
            for t in batch:
                if not t.get("scientific_name"):
                    continue
                if exclude_placeholders and bulk.is_placeholder(t["scientific_name"]):
                    stats["skipped_placeholders"] += 1
                    continue
                rows.append(to_row(t))
            try:
                for i in range(0, len(rows), INSERT_BATCH):
                    # bulk POST; rows that already exist are skipped, never overwritten
                    client.table("species").upsert(
                        rows[i : i + INSERT_BATCH], on_conflict="ncbi_tax_id", ignore_duplicates=True
                    ).execute()
                stats["inserted"] += len(rows)
            except Exception:
                stats["failed_batches"] += 1
            budget.check()
            if progress:
                progress(done, len(todo), dict(stats))
            if should_stop and should_stop():
                stats["cancelled"] = True
                break
    finally:
        if stats["inserted"]:
            try:  # the cached layout no longer matches the species table
                client.table("tree_layouts").delete().neq("cache_key", "").execute()
            except Exception:
                pass
        stats["disk_free_gb_after"] = round(budget.free() / GIB, 1)
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Bulk-import a taxon's species from NCBI Taxonomy.")
    ap.add_argument("root_taxid", type=int, help="e.g. 40674 for Mammalia")
    ap.add_argument("--rank", default="species")
    ap.add_argument("--include-placeholders", action="store_true", help='keep names like "Canis sp. 12"')
    ap.add_argument("--max-new", type=int, default=20_000)
    ap.add_argument("--dry-run", action="store_true", help="plan only; writes nothing")
    ap.add_argument("--floor-gb", type=float, default=100.0, help="free space to keep (default 100)")
    ap.add_argument("--budget-mb", type=float, default=300.0, help="max free space one run may use")
    a = ap.parse_args(argv)

    from app.sources.entrez import configure_entrez

    configure_entrez()
    budget = DiskBudget(floor_gb=a.floor_gb, growth_mb=a.budget_mb)

    def show(done: int, total: int, st: dict[str, Any]) -> None:
        print(f"  {done}/{total}  inserted {st['inserted']}  placeholders skipped {st['skipped_placeholders']}", flush=True)

    try:
        result = run_bulk_fetch(
            a.root_taxid, rank=a.rank, exclude_placeholders=not a.include_placeholders,
            max_new=a.max_new, dry_run=a.dry_run, budget=budget, progress=show,
        )
    except DiskBudgetError as e:
        print(f"refused by the disk guard: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
