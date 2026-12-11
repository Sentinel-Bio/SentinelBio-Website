"""Download NCBI's complete taxonomy as one file instead of thousands of API calls."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import httpx

TAXDUMP_URL = "https://ftp.ncbi.nlm.nih.gov/pub/taxonomy/new_taxdump/new_taxdump.tar.gz"
GIB = 1024**3


def download_taxdump(dest_dir: str | Path, *, floor_gb: float = 100.0, force: bool = False) -> Path:
    """Fetch ``new_taxdump.tar.gz`` into ``dest_dir`` (skipped if the same size is already there).

    Refuses to start if the download would leave less than ``floor_gb`` free on that disk.
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / "new_taxdump.tar.gz"
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        head = client.head(TAXDUMP_URL)
        head.raise_for_status()
        size = int(head.headers.get("content-length", 0))
        if target.exists() and size and target.stat().st_size == size and not force:
            print(f"already downloaded: {target} ({size / 1e6:.0f} MB)", file=sys.stderr)
            return target
        free_gb = (shutil.disk_usage(dest).free - size) / GIB
        if free_gb < floor_gb:
            raise RuntimeError(f"download would leave {free_gb:.0f} GB free, below the {floor_gb:.0f} GB floor")
        part = target.with_suffix(".part")
        done = 0
        with client.stream("GET", TAXDUMP_URL) as r, part.open("wb") as out:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 20):
                out.write(chunk)
                done += len(chunk)
                if size and (done // (1 << 20)) % 20 == 0:
                    print(f"  {done / 1e6:.0f} / {size / 1e6:.0f} MB", file=sys.stderr, flush=True)
        if size and part.stat().st_size != size:
            raise RuntimeError("download incomplete")
        part.replace(target)
    return target
