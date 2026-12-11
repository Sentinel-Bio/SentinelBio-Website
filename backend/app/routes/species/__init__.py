"""Species endpoints, assembled from focused sub-routers.

Registration order matters: static paths (``/tree``) must be registered before the
``/{taxid}`` catch-all, so the order below is deliberate.
"""
from __future__ import annotations

from fastapi import APIRouter

from . import detail, listing, ncbi_data, structures, tree

router = APIRouter()
for _sub in (listing, tree, detail, ncbi_data, structures):
    router.include_router(_sub.router)

__all__ = ["router"]
