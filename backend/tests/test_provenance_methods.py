import sys

from app import provenance
from app.methods import build_methods, non_default_params
from app.tools.registry import ParamDef, ToolDef, get_tool


def _tool(**kw):
    async def run(*_): ...

    return ToolDef(
        id="t", label="Aligner", description="Aligns things.", input_kind="none", run=run,
        params=[ParamDef(name="strategy", type="enum", label="S", default="auto"),
                ParamDef(name="op", type="float", label="OP", default=1.53)],
        citations=("Doe J (2020) A paper. J Stuff 1:1-2.",), **kw,
    )


def test_stable_hash_ignores_key_order():
    assert provenance.stable_hash({"a": 1, "b": [1, 2]}) == provenance.stable_hash({"b": [1, 2], "a": 1})
    assert provenance.stable_hash({"a": 1}) != provenance.stable_hash({"a": 2})


def test_probe_missing_binary_is_none_not_error():
    info = provenance.probe_executable("definitely-not-installed-xyz")
    assert info["path"] is None and info["version"] is None


def test_probe_real_binary_reports_a_version():
    # The interpreter itself answers --version; proves the subprocess path works.
    info = provenance.probe_executable(sys.executable)
    assert info["path"] and "Python" in (info["version"] or "")


def test_alternatives_pick_first_installed():
    info = provenance.probe_executable("nope-xyz|" + sys.executable)
    assert info["path"] == sys.executable


def test_collect_shape_for_a_real_tool():
    prov = provenance.collect(get_tool("mafft"), {"strategy": "auto"}, [])
    assert prov["tool"]["id"] == "mafft"
    assert prov["executables"][0]["name"] == "mafft"
    assert len(prov["params_sha256"]) == 64 and prov["platform"]["python"]


def test_every_tool_has_a_category_and_valid_executable_specs():
    from app.tools.registry import all_tools

    for t in all_tools():
        assert t.category != "Other", f"{t.id} has no category"
        assert all(isinstance(e, str) and e for e in t.executables)


def test_non_default_params_only():
    t = _tool()
    assert non_default_params(t, {"strategy": "auto", "op": 2.0, "extra": "x", "blank": ""}) == {
        "op": 2.0, "extra": "x"
    }


def test_methods_is_deterministic_and_complete():
    t = _tool()
    prov = {
        "executables": [{"name": "aligner", "version": "v1.2"}], "packages": {},
        "input_files": [{"name": "a.fasta", "sha256": "ab" * 32}],
        "platform": {"python": "3.12.1", "system": "Linux", "machine": "x86_64"},
    }
    runs = [
        {"id": "r2xxxxxxxx", "tool": "t", "status": "done", "label": "second", "params": {"op": 3},
         "created_at": "2026-01-02T00:00:00", "result": {"provenance": prov}},
        {"id": "r1xxxxxxxx", "tool": "t", "status": "done", "label": "first", "params": {},
         "created_at": "2026-01-01T00:00:00", "result": {"provenance": prov}},
        {"id": "r3xxxxxxxx", "tool": "t", "status": "failed", "params": {}, "created_at": "x"},
    ]
    md = build_methods({"name": "Demo"}, runs, {"t": t})
    assert md == build_methods({"name": "Demo"}, list(reversed(runs)), {"t": t})
    assert "Aligner was run 2 times (aligner v1.2)" in md
    assert "op=3" in md and "defaults" in md
    assert "a.fasta (abababababab)" in md
    assert md.index("first") < md.index("second")          # chronological
    assert "failed" not in md.lower().replace("_", "")      # failed runs excluded
    assert "Doe J (2020)" in md and "Python 3.12.1" in md


def test_methods_with_no_runs():
    assert "No completed tool runs" in build_methods({"name": "Empty"}, [], {})
