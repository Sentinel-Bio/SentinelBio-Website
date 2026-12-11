"""Sentinel Bio — FastAPI entrypoint.

`create_app()` assembles the application; `app` is the instance uvicorn serves
(`fastapi dev app/main.py`). Routers live in `app.routes`; add a new one to
`ROUTERS` below and it is mounted under `/api`.
"""
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import RedirectResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.auth import OptionalUser, RequireUser, try_user
from app.config import get_settings
from app.rate_limit import limiter
from app.routes import (
    admin,
    files,
    files_ncbi,
    members,
    methods,
    projects,
    species,
    tools,
    tree_pack,
)

# Mount order matters where path patterns overlap (FastAPI matches first-wins).
ROUTERS = [
    species.router,
    projects.router,
    admin.router,
    tools.router,
    methods.router,
    files.router,
    files_ncbi.router,
    members.router,
    tree_pack.router,
]


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Sentinel Bio", version="0.1.0")

    # Rate limiter — slowapi needs this wired into state and middleware.
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    @app.middleware("http")
    async def attach_user_to_request_state(request: Request, call_next):
        """Decode the JWT once per request so the rate limiter can key by user_id."""
        request.state.user = try_user(request.headers.get("authorization"))
        return await call_next(request)

    # The tree layout is several MB of repetitive JSON; gzip cuts it ~10x for slow links.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/me")
    async def me(user: OptionalUser) -> dict[str, object]:
        if user is None:
            return {"authenticated": False}
        return {"authenticated": True, "user_id": user.id, "email": user.email}

    @app.get("/protected")
    async def protected(user: RequireUser) -> dict[str, str]:
        return {"message": f"Hello, {user.email or user.id}"}

    for router in ROUTERS:
        app.include_router(router, prefix="/api")

    @app.middleware("http")
    async def legacy_collections_redirect(request: Request, call_next):
        """Redirect /api/collections/* to /api/projects/* for backwards compat."""
        if request.url.path.startswith("/api/collections"):
            new_path = request.url.path.replace("/api/collections", "/api/projects", 1)
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(url=f"{new_path}{query}", status_code=307)
        return await call_next(request)

    return app


app = create_app()
