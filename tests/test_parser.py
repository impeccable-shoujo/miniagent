from __future__ import annotations

from miniagent.parser import ToolCall, parse_llm_output, parse_native


def test_final_only():
    res = parse_llm_output("<final>你好</final>")
    assert res.final == "你好"
    assert res.tool_calls == []
    assert res.parse_error is None


def test_thought_and_final():
    res = parse_llm_output("<thought>先想一想</thought>\n<final>答案是 42</final>")
    assert res.thought == "先想一想"
    assert res.final == "答案是 42"


def test_single_tool_call():
    res = parse_llm_output(
        '<thought>算一下</thought><tool_call>{"name": "calculator", "arguments": {"expression": "1+1"}}</tool_call>'
    )
    assert res.thought == "算一下"
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "calculator"
    assert res.tool_calls[0].arguments == {"expression": "1+1"}
    assert res.final is None


def test_multiple_tool_calls():
    text = (
        '<tool_call>{"name": "weather", "arguments": {"city": "广州"}}</tool_call>'
        '<tool_call>{"name": "todo", "arguments": {"action": "add", "content": "带伞"}}</tool_call>'
    )
    res = parse_llm_output(text)
    assert [c.name for c in res.tool_calls] == ["weather", "todo"]
    assert [c.id for c in res.tool_calls] == ["call_0", "call_1"]


def test_fenced_json_tool_call():
    text = '<tool_call>```json\n{"name": "calculator", "arguments": {"expression": "2*3"}}\n```</tool_call>'
    res = parse_llm_output(text)
    assert res.tool_calls[0].arguments == {"expression": "2*3"}


def test_case_insensitive_tags():
    text = '<THOUGHT>大写</THOUGHT><TOOL_CALL>{"name": "weather", "arguments": {"city": "北京"}}</TOOL_CALL>'
    res = parse_llm_output(text)
    assert res.thought == "大写"
    assert res.tool_calls[0].name == "weather"


def test_fullwidth_braces_and_quotes():
    text = '<tool_call>｛“name”: “weather”, “arguments”: ｛“city”: “上海”｝｝</tool_call>'
    res = parse_llm_output(text)
    assert res.tool_calls[0].name == "weather"
    assert res.tool_calls[0].arguments == {"city": "上海"}


def test_plain_text_fallback():
    res = parse_llm_output("今天天气不错")
    assert res.final == "今天天气不错"
    assert res.used_fallback is True
    assert res.parse_error is None


def test_bare_json_tool_call_fallback():
    res = parse_llm_output('{"name": "weather", "arguments": {"city": "广州"}}')
    assert res.used_fallback is True
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "weather"


def test_malformed_tool_call_json_reports_error():
    res = parse_llm_output("<tool_call>{bad json</tool_call>")
    assert res.parse_error
    assert res.tool_calls == []
    assert res.final is None


def test_empty_output_reports_error():
    assert parse_llm_output("").parse_error
    assert parse_llm_output("   \n  ").parse_error


def test_tool_calls_take_precedence_over_final():
    text = (
        '<tool_call>{"name": "calculator", "arguments": {"expression": "1+1"}}</tool_call>'
        "<final>不该用这个</final>"
    )
    res = parse_llm_output(text)
    assert len(res.tool_calls) == 1
    assert res.final is None


def test_args_alias_supported():
    res = parse_llm_output('<tool_call>{"name": "todo", "args": {"action": "list"}}</tool_call>')
    assert res.tool_calls[0].arguments == {"action": "list"}


def test_unclosed_or_thought_only_falls_back_to_final():
    res = parse_llm_output("<thought>只有思考没有答案</thought>")
    assert res.used_fallback is True
    assert res.final == "只有思考没有答案"

    res2 = parse_llm_output("<thought>没闭合的思考")
    assert res2.final and res2.parse_error is None


def test_native_conversion():
    calls = [ToolCall(id="call_x", name="weather", arguments={"city": "广州"})]
    res = parse_native("想查天气", calls)
    assert res.tool_calls == calls
    assert res.thought == "想查天气"

    res_final = parse_native("直接回答", [])
    assert res_final.final == "直接回答"
    assert parse_native("", []).parse_error


def test_double_brace_tool_call_tolerated():
    res = parse_llm_output('<tool_call>{{"name": "calculator", "arguments": {"expression": "1+1"}}}</tool_call>')
    assert res.parse_error is None
    assert res.tool_calls[0].name == "calculator"
    assert res.tool_calls[0].arguments == {"expression": "1+1"}
