from __future__ import annotations

import pytest

from miniagent.errors import ToolRegistrationError
from miniagent.tools import ToolContext, ToolRegistry, ToolSpec, default_registry, load_builtin_tools, tool


def _ctx(tmp_path):
    return ToolContext(session_id="s_test", todo_state=[], data_dir=tmp_path)


def test_register_and_duplicate():
    reg = ToolRegistry()
    spec = ToolSpec("echo", "回显", {"type": "object", "properties": {}, "required": []}, lambda args, ctx: {"echo": args})
    reg.register(spec)
    assert reg.names() == ["echo"]
    assert reg.get("echo") is spec
    with pytest.raises(ToolRegistrationError):
        reg.register(spec)


def test_unknown_tool_result():
    r = ToolRegistry().execute("ghost", {}, _ctx(None))
    assert not r.ok and "未知工具" in r.error and "可用工具" in r.hint
    assert '"ok": false' in r.text


def test_schema_validation_failure_result():
    reg = ToolRegistry()
    reg.register(
        ToolSpec(
            "need_str",
            "需要字符串参数",
            {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
            lambda args, ctx: {"text": args["text"]},
        )
    )
    r = reg.execute("need_str", {"text": 123}, _ctx(None))
    assert not r.ok and "参数校验失败" in r.error


def test_render_for_prompt_contains_all_tools():
    from miniagent.tools import load_builtin_tools

    text = load_builtin_tools().render_for_prompt()
    for name in ["calculator", "search", "weather", "todo", "read_docs"]:
        assert f"### {name}" in text
        assert "参数 Schema:" in text


def test_handler_exception_is_captured():
    reg = ToolRegistry()

    def boom(args, ctx):
        raise RuntimeError("炸了")

    reg.register(ToolSpec("boom", "会抛异常", {"type": "object", "properties": {}}, boom))
    r = reg.execute("boom", {}, _ctx(None))
    assert not r.ok and "工具执行异常" in r.error and "炸了" in r.error


def test_unserializable_result_is_converted_to_failure():
    reg = ToolRegistry()
    reg.register(ToolSpec("weird", "返回不可序列化对象", {"type": "object", "properties": {}}, lambda args, ctx: {"v": complex(1, 2)}))
    r = reg.execute("weird", {}, _ctx(None))
    assert not r.ok and "无法序列化" in r.error
    assert '"ok": false' in r.text


def test_schemas_use_openai_tools_format():
    reg = load_builtin_tools()
    schemas = reg.schemas()
    assert {s["type"] for s in schemas} == {"function"}
    for s in schemas:
        fn = s["function"]
        assert fn["name"] in reg.names()
        assert fn["description"] and fn["parameters"]["type"] == "object"


def test_tool_decorator_registers_into_default_registry():
    @tool("demo_echo", "演示用回显工具", {"type": "object", "properties": {"v": {"type": "string"}}, "required": ["v"]})
    def demo_echo(args, ctx):
        return {"v": args["v"]}

    reg = default_registry()
    assert reg.get("demo_echo") is not None
    r = reg.execute("demo_echo", {"v": "hi"}, _ctx(None))
    assert r.ok and r.data == {"v": "hi"}
