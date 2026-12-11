"""NCBI Entrez + Datasets wrappers.

We use Biopython's Entrez module (simpler than raw HTTP and handles XML parsing).
For higher-throughput / modern replacement, NCBI's Datasets REST API is nicer
but less complete for pure taxonomy. Biopython for now.

Polite use:
- Always set `Entrez.email` and `Entrez.tool`
- Stay well under 3 req/s (NCBI's free tier)
- For bursts, get an API key and add `Entrez.api_key` (10 req/s)
"""
from app.sources.entrez import configure_entrez

configure_entrez()  # email / tool / API key come from settings (NCBI_EMAIL, NCBI_API_KEY)

from app.sources.ncbi.assemblies import *  # noqa: E402,F401,F403
from app.sources.ncbi.assemblies import _division_for_taxid  # noqa: E402,F401
from app.sources.ncbi.sequences import *  # noqa: E402,F401,F403
from app.sources.ncbi.sequences import _find_best_mrna_accession  # noqa: E402,F401
from app.sources.ncbi.taxonomy import *  # noqa: E402,F401,F403
