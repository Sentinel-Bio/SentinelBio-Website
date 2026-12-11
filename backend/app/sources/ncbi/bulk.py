"""Bulk NCBI Taxonomy access: many taxa per request, every request a POST.

The one-taxon-at-a-time calls in ``taxonomy.py`` cost ~4 requests (and a polite 1.5 s pause)
per species, which is hours for a large group. NCBI's E-utilities accept long ID lists in a
POST body, so here:

  * ``search_taxids`` — one ESearch POST (paged by 10,000) lists every TaxID in a subtree;
  * ``fetch_taxa``    — EFetch POSTs of up to 500 TaxIDs each return full records, lineage included.

10,000 species is therefore ~25 requests instead of ~40,000. Nothing is written to disk here.
"""
from __future__ import annotations

import io
import re
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from Bio import Entrez

from app.config import get_settings
from app.sources.ncbi.taxonomy import record_to_taxon

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
SEARCH_PAGE = 10_000
FETCH_BATCH = 500

# "Canis sp. 70-TX-03", "Mus cf. musculus", "unclassified Rodentia": names that stand for an
# unidentified animal rather than a described taxon. They bloat a tree of life, so the bulk
# import skips them by default.
_PLACEHOLDER = re.compile(
    r"(\b(sp|cf|aff|nr)\.(\s|$))|unclassified|environmental sample|uncultured", re.IGNORECASE
)


def is_placeholder(name: str) -> bool:
    return bool(_PLACEHOLDER.search(name or ""))


def _common() -> dict[str, str]:
    s = get_settings()
    params = {"tool": "sentinel-bio", "email": s.ncbi_email}
    if s.ncbi_api_key:
        params["api_key"] = s.ncbi_api_key
    return params


def _delay() -> float:
    # NCBI allows 3 requests/second without an API key and 10 with one.
    return 0.11 if get_settings().ncbi_api_key else 0.4


def _post(client: httpx.Client, endpoint: str, data: dict[str, Any], tries: int = 4) -> httpx.Response:
    """POST with a short backoff on rate limiting / transient server errors."""
    for attempt in range(tries):
        try:
            r = client.post(f"{EUTILS}/{endpoint}", data={**_common(), **data})
            if r.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError("retryable", request=r.request, response=r)
            r.raise_for_status()
            return r
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == tries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("unreachable")


def search_taxids(term: str, *, max_ids: int = 200_000) -> list[int]:
    """Every TaxID matching an NCBI Taxonomy query, e.g. ``txid40674[Subtree] AND species[Rank]``."""
    ids: list[int] = []
    start = 0
    with httpx.Client(timeout=60.0) as client:
        while len(ids) < max_ids:
            r = _post(client, "esearch.fcgi", {
                "db": "taxonomy", "term": term, "retmax": SEARCH_PAGE, "retstart": start, "retmode": "json",
            })
            result = r.json()["esearchresult"]
            chunk = [int(i) for i in result.get("idlist", [])]
            ids.extend(chunk)
            start += len(chunk)
            if not chunk or start >= int(result.get("count", 0)):
                break
            time.sleep(_delay())
    return ids[:max_ids]


def fetch_taxa(
    taxids: list[int],
    *,
    batch: int = FETCH_BATCH,
    on_batch: Callable[[int, int], None] | None = None,
) -> Iterator[list[dict[str, Any]]]:
    """Yield parsed taxon dicts (see ``record_to_taxon``), one list per EFetch POST."""
    with httpx.Client(timeout=120.0) as client:
        for i in range(0, len(taxids), batch):
            part = taxids[i : i + batch]
            r = _post(client, "efetch.fcgi", {
                "db": "taxonomy", "id": ",".join(str(t) for t in part), "retmode": "xml",
            })
            records = Entrez.read(io.BytesIO(r.content))
            yield [record_to_taxon(rec) for rec in records]
            if on_batch:
                on_batch(min(i + batch, len(taxids)), len(taxids))
            time.sleep(_delay())
