import pytest

from app.tools import registry
from app.tools.registry import DISPLAY_ORDER, ParamDef, ToolDef, all_tools, get_tool, list_tools


def test_every_tool_module_is_discovered():
    ids = [t.id for t in all_tools()]
    assert set(DISPLAY_ORDER) <= set(ids), "a tool in DISPLAY_ORDER failed to register"
    assert len(ids) == len(set(ids))


def test_display_order_is_respected():
    ids = [t.id for t in all_tools()]
    listed = [i for i in ids if i in DISPLAY_ORDER]
    assert listed == [i for i in DISPLAY_ORDER if i in ids]


def test_unknown_tool_is_none():
    assert get_tool("does-not-exist") is None


def test_public_dict_is_json_safe_and_hides_run():
    import json

    payload = list_tools()
    json.dumps(payload)
    assert all("run" not in t for t in payload)
    mafft = next(t for t in payload if t["id"] == "mafft")
    assert {p["name"] for p in mafft["params"]} >= {"strategy", "gap_open_penalty"}


def test_duplicate_id_with_different_run_is_rejected():
    async def a(*_): ...
    async def b(*_): ...

    registry.register(ToolDef(id="_t_dup", label="x", description="", input_kind="none", run=a))
    try:
        with pytest.raises(ValueError):
            registry.register(
                ToolDef(id="_t_dup", label="y", description="", input_kind="none", run=b)
            )
    finally:
        registry._REGISTRY.pop("_t_dup", None)


def test_accepts_log_detection():
    async def old(inputs, params, project_id): ...
    async def new(inputs, params, project_id, log=None): ...

    assert not ToolDef(id="o", label="", description="", input_kind="none", run=old).accepts_log
    assert ToolDef(id="n", label="", description="", input_kind="none", run=new).accepts_log


def test_param_def_serialises_all_fields():
    d = ToolDef(
        id="t", label="T", description="", input_kind="none",
        params=[ParamDef(name="p", type="int", label="P", default=1)],
    ).to_public_dict()
    assert d["params"][0]["default"] == 1 and "category" in d["params"][0]
