"""Run provenance: everything needed to say *exactly* what produced a result.

Each finished tool run stores a `provenance` block inside `tool_runs.result` (a jsonb
column, so no schema change): versions of the external programs and Python packages
the tool uses, parameter and input checksums, platform and application version.
The Methods generator (`app.methods`) and any external reproduction attempt read it
back from there.

Version probing is best-effort and cached per process: a missing binary or an
unrecognised `--version` flag yields `"version": None`, never an exception.
"""
from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
from functools import cache
from importlib import metadata
from typing import Any

from app.tools.registry import ToolDef

SCHEMA_VERSION = 1
APP_VERSION = "0.1.0"
_VERSION_FLAGS = ("--version", "-version", "-v")


@cache
def probe_executable(spec: str) -> dict[str, Any]:
    """Resolve `spec` ("name" or "a|b|c" alternatives) to a path and version string."""
    for name in spec.split("|"):
        path = shutil.which(name)
        if not path:
            continue
        return {"name": name, "path": path, "version": _probe_version(path)}
    return {"name": spec.split("|")[0], "path": None, "version": None}


def _probe_version(path: str) -> str | None:
    for flag in _VERSION_FLAGS:
        try:
            proc = subprocess.run(
                [path, flag], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL
            )
        except (OSError, subprocess.SubprocessError):
            continue
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        if line and proc.returncode in (0, 1):
            return line[:200]
    return None


@cache
def package_version(dist: str) -> str | None:
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None


def stable_hash(obj: Any) -> str:
    """SHA-256 of a canonical JSON rendering (key order and whitespace independent)."""
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def describe_input_files(client, file_ids: list[str]) -> list[dict[str, Any]]:
    """Name + checksum of each project file a run consumed (best effort)."""
    if not file_ids:
        return []
    try:
        rows = (
            client.table("project_files")
            .select("id, name, sha256, size, source")
            .in_("id", file_ids)
            .execute()
            .data
            or []
        )
    except Exception:
        return []
    by_id = {r["id"]: r for r in rows}
    return [
        {k: by_id[i].get(k) for k in ("id", "name", "sha256", "size", "source")}
        for i in file_ids
        if i in by_id
    ]


def collect(
    tool: ToolDef,
    params: dict[str, Any],
    input_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the provenance block for one run of `tool` (blocking: probes subprocesses)."""
    return {
        "schema": SCHEMA_VERSION,
        "tool": {"id": tool.id, "label": tool.label},
        "executables": [probe_executable(spec) for spec in tool.executables],
        "packages": {d: package_version(d) for d in tool.packages},
        "params_sha256": stable_hash(params),
        "input_files": input_files or [],
        "platform": {
            "python": sys.version.split()[0],
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "app_version": APP_VERSION,
    }
