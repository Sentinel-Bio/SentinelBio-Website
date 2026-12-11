"""Build the tree pack from NCBI's taxonomy dump.

    uv run python -m app.taxpack.build --download      # fetch the dump (156 MB) and build
    uv run python -m app.taxpack.build                 # rebuild from the dump already on disk

Pipeline
--------
1. **parse**   nodes.dmp / names.dmp (streamed from the tar; ~2.7 M taxa, held in flat arrays).
2. **filter**  keep species-rank taxa under *cellular organisms* whose name is a real taxon (not
               "Canis sp. 12" or an environmental sample), and every ancestor that has one.
3. **compress** fold single-child chains ("Mammalia > Theria > Eutheria > ...") into one edge;
               the folded names are kept as ``via`` so lineages can still be shown.
4. **number**  order siblings by name and give every node ``n`` (species below it), ``s`` (index of
               its first species among all species) and ``h`` (height above the tips). The
               renderer needs nothing else to place a node on the circle.
5. **tile**    nodes with big subtrees stay in the *skeleton*; the biggest subtree that fits
               ``max_tile`` becomes one tile file and a collapsed *stub* in the skeleton.
6. **write**   JSON, gzip-compressed once at build time, plus a SQLite name index for search.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sqlite3
import sys
import tarfile
import time
from array import array
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.sources.ncbi.bulk import is_placeholder

CELLULAR_ORGANISMS = 131567
FLAG_PAGE = 1  # the taxon has a species page in the database
FLAG_STUB = 2  # a collapsed group: its subtree lives in tiles/<taxid>.json.gz
FLAG_SYNTHETIC = 4  # a grouping we added for a hypothesis; not an NCBI taxon
GIB = 1024**3

# Extra placeholder shapes in bacteria and archaea, mostly names given to metagenome-assembled
# genomes: "Acidobacteria bacterium RBG_16_64_8", "Methanobacteriales archaeon".
_MAG_WORDS = re.compile(r"\b(bacterium|archaeon)\b", re.IGNORECASE)


def is_placeholder_name(name: str) -> bool:
    """A name that stands for an unidentified organism rather than a described taxon."""
    return is_placeholder(name) or bool(_MAG_WORDS.search(name))


def is_bag_name(name: str) -> bool:
    """NCBI's catch-all folders ("unclassified Bacteria", "environmental samples", "uncultured ...").

    They are not taxa: they hold tens of thousands of automatically generated names as direct
    children, which would also make the tree impossible to tile.
    """
    n = name.lower()
    return n.startswith(("unclassified ", "uncultured ")) or "environmental samples" in n


# ─── 1. parse ───────────────────────────────────────────────────────────────

def _fields(lines: Iterable[bytes | str]) -> Iterator[list[str]]:
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\n")
        if line.endswith("\t|"):
            line = line[:-2]
        yield line.split("\t|\t")


def _member_lines(tar_path: Path, member: str) -> Iterator[bytes]:
    """Stream the lines of one file inside the tar.gz without extracting anything to disk."""
    with tarfile.open(tar_path, "r|gz") as tar:
        for m in tar:
            if m.name.split("/")[-1] == member:
                f = tar.extractfile(m)
                if f is None:
                    raise RuntimeError(f"{member} is not a regular file")
                yield from f
                return
    raise FileNotFoundError(f"{member} not found in {tar_path}")


@dataclass
class Taxonomy:
    """The raw NCBI taxonomy in flat arrays indexed by TaxID (cheap even for millions of taxa)."""

    parent: array  # 'i'
    rank: array  # 'B' (index into ranks)
    ranks: list[str]
    sci: dict[int, str] = field(default_factory=dict)
    common: dict[int, str] = field(default_factory=dict)

    @property
    def size(self) -> int:
        return len(self.parent)


def parse_nodes(lines: Iterable[bytes | str]) -> Taxonomy:
    ids, pars, rks = array("i"), array("i"), array("B")
    ranks: list[str] = []
    code: dict[str, int] = {}
    for f in _fields(lines):
        if len(f) < 3:
            continue
        r = f[2]
        if r not in code:
            code[r] = len(ranks)
            ranks.append(r)
        ids.append(int(f[0]))
        pars.append(int(f[1]))
        rks.append(code[r])
    top = max(ids) + 1 if ids else 1
    parent, rank = array("i", [0]) * top, array("B", [0]) * top
    for i, p, r in zip(ids, pars, rks, strict=True):
        parent[i], rank[i] = p, r
    return Taxonomy(parent=parent, rank=rank, ranks=ranks)


def parse_names(lines: Iterable[bytes | str], tax: Taxonomy, keep: bytearray | None = None) -> None:
    """Fill ``tax.sci`` / ``tax.common`` (only for taxa flagged in ``keep`` when it is given)."""
    for f in _fields(lines):
        if len(f) < 4:
            continue
        tid = int(f[0])
        if keep is not None and (tid >= len(keep) or not keep[tid]):
            continue
        cls = f[3]
        if cls == "scientific name":
            tax.sci[tid] = f[1]
        elif cls == "genbank common name":
            tax.common[tid] = f[1]
        elif cls == "common name" and tid not in tax.common:
            tax.common[tid] = f[1]


def load_taxdump(tar_path: Path) -> Taxonomy:
    tax = parse_nodes(_member_lines(tar_path, "nodes.dmp"))
    keep = bytearray(tax.size)  # names only matter for taxa under the root, but that is most of them
    for i in range(tax.size):
        keep[i] = 1
    parse_names(_member_lines(tar_path, "names.dmp"), tax, keep)
    return tax


# ─── two-domain tree ────────────────────────────────────────────────────────

EUKARYOTA = 2759
TWO_DOMAIN_SISTER = "Candidatus Heimdallarchaeota"  # the Asgard archaea closest to eukaryotes
TWO_DOMAIN_NAME = "Heimdallarchaeota + Eukaryota"


def apply_two_domains(tax: Taxonomy) -> int | None:
    """Re-attach Eukaryota *inside* Archaea, as NCBI does not.

    NCBI keeps three domains (Bacteria, Archaea, Eukaryota). In the two-domain ("eocyte") tree of
    life, eukaryotes arose from within the Archaea, as the sister group of the Heimdallarchaeota
    (Asgard archaea). A placeholder node joins the two; it is flagged ``FLAG_SYNTHETIC`` so the
    page can say it is a hypothesis rather than an NCBI taxon. Returns its id, or None when the
    groups are missing (then the tree is left as NCBI has it).
    """
    if tax.sci.get(EUKARYOTA) != "Eukaryota":
        return None
    sister = next((t for t, n in tax.sci.items() if n == TWO_DOMAIN_SISTER), None)
    if sister is None:
        return None
    if "clade" not in tax.ranks:
        tax.ranks.append("clade")
    new = tax.size  # first unused id
    tax.parent.append(tax.parent[sister])
    tax.rank.append(tax.ranks.index("clade"))
    tax.sci[new] = TWO_DOMAIN_NAME
    tax.parent[sister] = new
    tax.parent[EUKARYOTA] = new
    return new


# ─── 2-4. filter, compress, number ──────────────────────────────────────────

@dataclass
class Tree:
    """The compressed tree in pre-order: a node's parent always has a smaller index."""

    taxid: list[int] = field(default_factory=list)
    parent: list[int] = field(default_factory=list)  # index of parent, -1 for the root
    rank: list[int] = field(default_factory=list)
    name: list[str] = field(default_factory=list)
    via: list[list[tuple[str, int]]] = field(default_factory=list)  # folded ancestors (name, rank)
    via_ids: list[list[int]] = field(default_factory=list)
    n: list[int] = field(default_factory=list)  # species below (1 for a species)
    h: list[int] = field(default_factory=list)  # height above the tips (0 for a species)
    lo: list[int] = field(default_factory=list)  # index of the first species below
    size: list[int] = field(default_factory=list)  # nodes in the subtree, itself included
    ranks: list[str] = field(default_factory=list)
    common: dict[int, str] = field(default_factory=dict)  # node index -> common name
    synthetic: set[int] = field(default_factory=set)  # taxids of groupings we added
    topology: str = "ncbi"


def build_tree(
    tax: Taxonomy,
    root: int = CELLULAR_ORGANISMS,
    *,
    exclude_placeholders: bool = True,
    two_domains: bool = False,
) -> Tree:
    synthetic: set[int] = set()
    if two_domains:
        new = apply_two_domains(tax)
        if new is not None:
            synthetic.add(new)
    species_code = tax.ranks.index("species") if "species" in tax.ranks else -1
    top = tax.size

    # children of every taxon (CSR layout: one flat array instead of millions of lists)
    count = array("i", [0]) * (top + 1)
    for t in range(1, top):
        p = tax.parent[t]
        if p != t and 0 < p < top:
            count[p] += 1
    start = array("i", [0]) * (top + 2)
    for t in range(top):
        start[t + 1] = start[t] + count[t]
    fill = array("i", start[: top + 1])
    kids = array("i", [0]) * start[top]
    for t in range(1, top):
        p = tax.parent[t]
        if p != t and 0 < p < top:
            kids[fill[p]] = t
            fill[p] += 1

    # keep species, count species per taxon (breadth-first from the root; never below a species)
    order = [root]
    i = 0
    while i < len(order):
        t = order[i]
        i += 1
        if tax.rank[t] != species_code:
            for c in kids[start[t] : start[t + 1]]:
                if exclude_placeholders and is_bag_name(tax.sci.get(c, "")):
                    continue  # skip the whole catch-all folder
                order.append(c)
    leaves = array("i", [0]) * top
    for t in order:
        if tax.rank[t] == species_code:
            name = tax.sci.get(t, "")
            if name and not (exclude_placeholders and is_placeholder_name(name)):
                leaves[t] = 1
    # Children come after their parent in breadth-first order, so walking it backwards adds every
    # taxon's species count to its parent exactly once.
    for t in reversed(order):
        if t != root and leaves[t]:
            leaves[tax.parent[t]] += leaves[t]

    def kept_kids(t: int) -> list[int]:
        if tax.rank[t] == species_code:
            return []
        return [c for c in kids[start[t] : start[t + 1]] if leaves[c] > 0]

    # compress chains and emit in pre-order, siblings sorted by name
    tree = Tree(ranks=list(tax.ranks), synthetic=synthetic, topology="two-domain" if synthetic else "ncbi")
    stack: list[tuple[int, int]] = [(root, -1)]
    while stack:
        t, pidx = stack.pop()
        folded: list[int] = []
        ks = kept_kids(t)
        while len(ks) == 1:
            folded.append(t)
            t = ks[0]
            ks = kept_kids(t)
        idx = len(tree.taxid)
        tree.taxid.append(t)
        tree.parent.append(pidx)
        tree.rank.append(tax.rank[t])
        tree.name.append(tax.sci.get(t, str(t)))
        tree.via.append([(tax.sci.get(f, str(f)), tax.rank[f]) for f in folded])
        tree.via_ids.append(folded)
        if t in tax.common:
            tree.common[idx] = tax.common[t]
        ks.sort(key=lambda c: tax.sci.get(c, "").lower(), reverse=True)  # reversed: stack pops A..Z
        stack.extend((c, idx) for c in ks)

    # number: species below (n), height (h), subtree size, first-species index (lo)
    m = len(tree.taxid)
    tree.n, tree.h, tree.size, tree.lo = [0] * m, [0] * m, [1] * m, [0] * m
    for i in range(m - 1, -1, -1):
        if tree.n[i] == 0:  # a tip
            tree.n[i] = 1
        p = tree.parent[i]
        if p >= 0:
            tree.n[p] += tree.n[i]
            tree.h[p] = max(tree.h[p], tree.h[i] + 1)
            tree.size[p] += tree.size[i]
    cursor = [0] * m
    for i in range(m):
        p = tree.parent[i]
        tree.lo[i] = 0 if p < 0 else cursor[p]
        if p >= 0:
            cursor[p] += tree.n[i]
        cursor[i] = tree.lo[i]
    return tree


# ─── 5. tile ────────────────────────────────────────────────────────────────

SKELETON = -1


def assign_tiles(tree: Tree, max_tile: int, min_stub: int) -> list[int]:
    """Return, per node, SKELETON or the index of the tile root whose tile contains it.

    A tile root is a node whose subtree has at most ``max_tile`` nodes while its parent's has more.
    Tiny subtrees (under ``min_stub`` nodes) stay in the skeleton: a file for three nodes is waste.
    """
    where = [SKELETON] * len(tree.taxid)
    for i in range(1, len(tree.taxid)):
        p = tree.parent[i]
        if where[p] != SKELETON:
            where[i] = where[p]
        elif tree.size[i] <= max_tile and tree.size[i] >= min_stub and tree.size[p] > max_tile:
            where[i] = i
    return where


# ─── 6. write ───────────────────────────────────────────────────────────────

def _columns(tree: Tree, idxs: list[int], local_parent: dict[int, int], flags: dict[int, int]) -> dict[str, Any]:
    pos = {g: k for k, g in enumerate(idxs)}
    cols: dict[str, Any] = {
        "t": [tree.taxid[i] for i in idxs],
        "p": [local_parent.get(i, -1) if tree.parent[i] >= 0 else -1 for i in idxs],
        "k": [tree.rank[i] for i in idxs],
        "n": [tree.n[i] for i in idxs],
        "s": [tree.lo[i] for i in idxs],
        "h": [tree.h[i] for i in idxs],
        "f": [flags.get(i, 0) for i in idxs],
        "nm": [tree.name[i] for i in idxs],
    }
    cm = {pos[i]: tree.common[i] for i in idxs if i in tree.common}
    vv = {pos[i]: "|".join(f"{nm}~{r}" for nm, r in tree.via[i]) for i in idxs if tree.via[i]}
    if cm:
        cols["cm"] = cm
    if vv:
        cols["v"] = vv
    return cols


def _dump_gz(path: Path, obj: Any) -> int:
    data = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    with gzip.GzipFile(path, "wb", compresslevel=9, mtime=0) as f:
        f.write(data)
    return path.stat().st_size


def write_pack(
    tree: Tree,
    out_dir: Path,
    *,
    max_tile: int = 5000,
    min_stub: int = 12,
    page_taxids: set[int] | None = None,
    source: str = "",
) -> dict[str, Any]:
    """Write skeleton + tiles + search index into ``out_dir`` and return the manifest."""
    (out_dir / "tiles").mkdir(parents=True, exist_ok=True)
    where = assign_tiles(tree, max_tile, min_stub)
    page = page_taxids or set()
    flags = {
        i: (FLAG_PAGE if tree.taxid[i] in page else 0) | (FLAG_SYNTHETIC if tree.taxid[i] in tree.synthetic else 0)
        for i in range(len(tree.taxid))
    }
    for i, w in enumerate(where):
        if w == i:
            flags[i] |= FLAG_STUB

    skeleton = [i for i, w in enumerate(where) if w == SKELETON or w == i]
    sk_pos = {g: k for k, g in enumerate(skeleton)}
    _dump_gz(out_dir / "skeleton.json.gz", _columns(tree, skeleton, {g: sk_pos[tree.parent[g]] for g in skeleton[1:]}, flags))

    members: dict[int, list[int]] = {}
    for i, w in enumerate(where):
        if w >= 0:
            members.setdefault(w, []).append(i)
    tile_bytes = 0
    for root, idxs in members.items():
        idxs = sorted(idxs)  # pre-order is preserved by sorting (parents have smaller indices)
        pos = {g: k for k, g in enumerate(idxs)}
        local = {g: pos[tree.parent[g]] for g in idxs if g != root}
        tile_bytes += _dump_gz(out_dir / "tiles" / f"{tree.taxid[root]}.json.gz", _columns(tree, idxs, local, flags))

    _write_search_index(tree, where, out_dir / "names.sqlite")

    manifest = {
        "version": out_dir.name,
        "root": tree.taxid[0],
        "total_leaves": tree.n[0],
        "height": tree.h[0],
        "ranks": tree.ranks,
        "topology": tree.topology,
        "nodes": len(tree.taxid),
        "skeleton_nodes": len(skeleton),
        "tiles": len(members),
        "limits": {"max_tile": max_tile, "min_stub": min_stub},
        "source": source,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bytes": {
            "skeleton": (out_dir / "skeleton.json.gz").stat().st_size,
            "tiles": tile_bytes,
            "search": (out_dir / "names.sqlite").stat().st_size,
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def _write_search_index(tree: Tree, where: list[int], path: Path) -> None:
    """name -> where to find it in the tree. Includes names folded into a chain and common names."""
    if path.exists():
        path.unlink()
    db = sqlite3.connect(path)
    db.execute("create table names (lname text, name text, taxid integer, target integer, tile integer, n integer, rank integer)")

    def rows() -> Iterator[tuple[Any, ...]]:
        for i, tid in enumerate(tree.taxid):
            w = where[i]
            tile = tree.taxid[w] if w >= 0 else 0
            yield (tree.name[i].lower(), tree.name[i], tid, tid, tile, tree.n[i], tree.rank[i])
            if i in tree.common:
                yield (tree.common[i].lower(), tree.common[i], tid, tid, tile, tree.n[i], tree.rank[i])
            for (nm, rk), fid in zip(tree.via[i], tree.via_ids[i], strict=True):
                yield (nm.lower(), nm, fid, tid, tile, tree.n[i], rk)

    batch: list[tuple[Any, ...]] = []
    for r in rows():
        batch.append(r)
        if len(batch) >= 100_000:
            db.executemany("insert into names values (?,?,?,?,?,?,?)", batch)
            batch.clear()
    db.executemany("insert into names values (?,?,?,?,?,?,?)", batch)
    db.execute("create index names_lname on names (lname)")
    db.commit()
    db.execute("vacuum")
    db.close()


# ─── command line ───────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    from app.config import get_settings
    from app.taxpack.download import download_taxdump

    s = get_settings()
    ap = argparse.ArgumentParser(description="Build the tree pack from NCBI's taxonomy dump.")
    ap.add_argument("--download", action="store_true", help="fetch new_taxdump.tar.gz first (156 MB)")
    ap.add_argument("--root", type=int, default=CELLULAR_ORGANISMS, help="subtree to build (default: cellular organisms)")
    ap.add_argument("--include-placeholders", action="store_true")
    ap.add_argument("--three-domains", action="store_true", help="keep NCBI's Bacteria / Archaea / Eukaryota split (default: two-domain tree)")
    ap.add_argument("--max-tile", type=int, default=5000)
    ap.add_argument("--min-stub", type=int, default=12)
    ap.add_argument("--floor-gb", type=float, default=100.0, help="free space to keep on the disk (default 100)")
    ap.add_argument("--no-db-flags", action="store_true", help="do not look up which taxa have a species page")
    a = ap.parse_args(argv)

    dump_dir = Path(s.taxdump_dir)
    tar_path = dump_dir / "new_taxdump.tar.gz"
    if a.download or not tar_path.exists():
        tar_path = download_taxdump(dump_dir, floor_gb=a.floor_gb)

    pack_root = Path(s.tree_pack_dir)
    pack_root.mkdir(parents=True, exist_ok=True)
    import shutil

    free_gb = shutil.disk_usage(pack_root).free / GIB
    if free_gb - 0.6 < a.floor_gb:  # a full pack is roughly 0.3-0.5 GB
        print(f"refusing: only {free_gb:.0f} GB free and the floor is {a.floor_gb:.0f} GB", file=sys.stderr)
        return 2

    t0 = time.time()
    print("reading the taxonomy dump ...", flush=True)
    tax = load_taxdump(tar_path)
    print(f"  {tax.size:,} ids, {len(tax.sci):,} names  ({time.time() - t0:.0f}s)", flush=True)
    tree = build_tree(tax, a.root, exclude_placeholders=not a.include_placeholders, two_domains=not a.three_domains)
    print(f"  tree: {len(tree.taxid):,} nodes, {tree.n[0]:,} species, height {tree.h[0]}  ({time.time() - t0:.0f}s)", flush=True)

    page: set[int] | None = None
    if not a.no_db_flags:
        try:
            from app.db import select_all
            from app.supabase_client import service_client

            c = service_client()
            page = {r["ncbi_tax_id"] for r in select_all(lambda x, y: c.table("species").select("ncbi_tax_id").order("ncbi_tax_id").range(x, y))}
            print(f"  {len(page):,} taxa have a species page", flush=True)
        except Exception as e:  # the pack is still useful without the page flags
            print(f"  (skipping page flags: {e})", flush=True)

    version = time.strftime("%Y%m%d-%H%M%S")
    out = pack_root / version
    manifest = write_pack(tree, out, max_tile=a.max_tile, min_stub=a.min_stub, page_taxids=page,
                          source=f"NCBI new_taxdump {tar_path.stat().st_mtime:.0f}")
    (pack_root / "latest.json").write_text(json.dumps({"version": version}))
    print(json.dumps(manifest, indent=1))
    print(f"done in {time.time() - t0:.0f}s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
