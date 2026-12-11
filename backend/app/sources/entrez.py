"""One place that configures Biopython's global `Entrez` client from settings."""
from __future__ import annotations

from Bio import Entrez

from app.config import get_settings


def configure_entrez() -> None:
    """Set the contact email / tool name / optional API key NCBI asks every client to send.

    `Entrez` is process-global, so calling this more than once is harmless.
    """
    settings = get_settings()
    Entrez.email = settings.ncbi_email
    Entrez.tool = "sentinel-bio"
    if settings.ncbi_api_key:
        Entrez.api_key = settings.ncbi_api_key  # raises the limit from 3 to 10 req/s
