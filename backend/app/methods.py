"""Generate a publication-style Methods section from a project's finished tool runs.

Pure function over plain dicts (no I/O), so it is deterministic and unit-testable:
the same runs always yield the same text. Versions and parameter values come from
what was actually recorded at run time (`result.provenance`), not from whatever is
installed now.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Any

from app.tools.registry import ToolDef


def _fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(_fmt(v) for v in value) or "(empty)"
    text = str(value)
    return text if len(text) <= 80 else text[:77] + "…"


def non_default_params(tool: ToolDef | None, params: dict[str, Any]) -> dict[str, Any]:
    """Parameters whose value differs from the tool's declared default."""
    defaults = {p.name: p.default for p in tool.params} if tool else {}
    out: dict[str, Any] = {}
    for key, value in (params or {}).items():
        if value in (None, ""):
            continue
        if key in defaults and defaults[key] == value:
            continue
        out[key] = value
    return out


def _version_phrase(prov: dict[str, Any]) -> str:
    bits = []
    for exe in prov.get("executables", []):
        if exe.get("version"):
            bits.append(f"{exe['name']} {exe['version']}")
        else:
            bits.append(f"{exe['name']} (version not recorded)")
    for dist, ver in (prov.get("packages") or {}).items():
        bits.append(f"{dist} {ver}" if ver else dist)
    return "; ".join(bits)


def build_methods(
    project: dict[str, Any],
    runs: list[dict[str, Any]],
    tools: dict[str, ToolDef],
) -> str:
    """Markdown Methods section for the project's `done` runs (oldest first)."""
    done = sorted(
        (r for r in runs if r.get("status") == "done"), key=lambda r: r.get("created_at") or ""
    )
    lines = [f"# Computational methods — {project.get('name', 'project')}", ""]
    if not done:
        lines.append("_No completed tool runs yet._")
        return "\n".join(lines) + "\n"

    by_tool: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    for r in done:
        by_tool.setdefault(r["tool"], []).append(r)

    lines += [
        "Analyses were run on the Sentinel Bio platform; every step below was executed "
        "server-side and its software versions, parameters and input checksums were "
        "recorded at run time.",
        "",
    ]

    references: list[str] = []
    for tool_id, tool_runs in by_tool.items():
        tool = tools.get(tool_id)
        label = tool.label if tool else tool_id
        prov = ((tool_runs[-1].get("result") or {}).get("provenance")) or {}
        versions = _version_phrase(prov)
        n = len(tool_runs)
        lines.append(f"## {label}")
        lines.append("")
        sentence = f"{label} was run {n} time{'s' if n != 1 else ''}"
        if versions:
            sentence += f" ({versions})"
        lines.append(sentence + ".")
        if tool and tool.description:
            lines.append(f"_{tool.description}_")
        lines.append("")
        lines.append("| run | date (UTC) | non-default parameters | inputs (sha256, first 12) |")
        lines.append("|---|---|---|---|")
        for r in tool_runs:
            prov_r = ((r.get("result") or {}).get("provenance")) or {}
            params = non_default_params(tool, r.get("params") or {})
            ptxt = "; ".join(f"{k}={_fmt(v)}" for k, v in sorted(params.items())) or "defaults"
            inputs = (
                ", ".join(
                    f"{f.get('name')} ({(f.get('sha256') or 'n/a')[:12]})"
                    for f in prov_r.get("input_files", [])
                )
                or "—"
            )
            date = (r.get("finished_at") or r.get("created_at") or "")[:19].replace("T", " ")
            name = (r.get("label") or r["id"][:8]).replace("|", "/")
            lines.append(f"| {name} | {date} | {ptxt} | {inputs} |")
        lines.append("")
        for c in tool.citations if tool else ():
            if c not in references:
                references.append(c)

    plat = next(
        (
            (r.get("result") or {}).get("provenance", {}).get("platform")
            for r in reversed(done)
            if (r.get("result") or {}).get("provenance")
        ),
        None,
    )
    if plat:
        lines += [
            f"Runs executed under Python {plat.get('python')} on "
            f"{plat.get('system')} {plat.get('machine')}.",
            "",
        ]
    if references:
        lines += ["## References", ""] + [f"- {c}" for c in sorted(references)] + [""]
    return "\n".join(lines)
