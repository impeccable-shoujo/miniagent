from __future__ import annotations

import json

import httpx

from miniagent.llm import OpenAICompatClient
from miniagent.loop import AgentLoop
from miniagent.memory import MemoryItem, MemoryStore
from miniagent.session import SessionStore
from miniagent.tools import ToolSpec, load_builtin_tools
from miniagent.trace import read_trace


def _sse_bytes(*events) -> bytes:
    lines: list[str] = []
    for event in events:
        lines.append("data: " + (event if isinstance(event, str) else json.dumps(event, ensure_ascii=False)))
        lines.append("")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _tool_call(name: str, args: dict, thought: str = "思考") -> str:
    return (
        f"<thought>{thought}</thought>\n"
        f'<tool_call>{{"name": "{name}", "arguments": {json.dumps(args, ensure_ascii=False)}}}</tool_call>'
    )


def _final(text: str) -> str:
    return f"<thought>整理回答</thought>\n<final>{text}</final>"


def _chat_calls(llm):
    return [call for call in llm.calls if call["purpose"] == "chat"]


def test_direct_reply(loop_factory):
    loop, llm, session, store, _ = loop_factory([{"text": _final("你好")}])
    result = loop.run_turn(session, "hi")
    assert result.final_text == "你好"
    assert result.steps == 1 and result.stopped_reason == "final" and result.truncated is False
    assert [m.role for m in session.messages] == ["user", "assistant"]
    assert len(_chat_calls(llm)) == 1


def test_single_tool_then_final(loop_factory):
    loop, llm, session, store, _ = loop_factory(
        [{"text": _tool_call("calculator", {"expression": "1+2"})}, {"text": _final("结果是 3")}]
    )
    result = loop.run_turn(session, "1+2 等于几")
    assert result.final_text == "结果是 3"
    assert result.steps == 2
    assert [m.role for m in session.messages] == ["user", "assistant", "tool", "assistant"]
    tool_msg = session.messages[2]
    assert tool_msg.name == "calculator" and '"result": 3' in tool_msg.content
    second_call = _chat_calls(llm)[1]
    assert second_call["messages"][-1].role == "tool"


def test_multiple_tool_calls_in_one_response(loop_factory):
    text = (
        '<thought>查天气并记待办</thought>'
        '<tool_call>{"name": "weather", "arguments": {"city": "广州"}}</tool_call>'
        '<tool_call>{"name": "todo", "arguments": {"action": "add", "content": "明天带伞"}}</tool_call>'
    )
    loop, llm, session, store, _ = loop_factory([{"text": text}, {"text": _final("都办好了")}])
    result = loop.run_turn(session, "查广州天气并记待办：明天带伞")
    assert result.final_text == "都办好了"
    assert result.steps == 2
    assert [m.role for m in session.messages] == ["user", "assistant", "tool", "tool", "assistant"]
    assert session.todo_state[0]["content"] == "明天带伞"
    assert session.todo_state[0]["done"] is False


def test_two_step_tool_chain(loop_factory):
    script = [
        {"text": _tool_call("calculator", {"expression": "10 * 10"})},
        {"text": _tool_call("todo", {"action": "add", "content": "结果是 100"})},
        {"text": _final("计算并记录了待办")},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    result = loop.run_turn(session, "算 10*10 并记待办")
    assert result.final_text == "计算并记录了待办"
    assert result.steps == 3
    assert session.todo_state[0]["content"] == "结果是 100"


def test_pure_chat_follow_up_keeps_history(loop_factory):
    loop, llm, session, store, _ = loop_factory([{"text": _final("记住了")}, {"text": _final("你刚才说你好")}])
    loop.run_turn(session, "你好")
    result = loop.run_turn(session, "我刚才说什么？")
    assert result.final_text == "你刚才说你好"
    assert [m.role for m in session.messages] == ["user", "assistant", "user", "assistant"]
    second_messages = _chat_calls(llm)[1]["messages"]
    assert [m.role for m in second_messages] == ["system", "user", "assistant", "user"]
    assert "记住了" in second_messages[2].content


def test_tool_follow_up_sees_previous_tool_result(loop_factory):
    script = [
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"text": _final("等于 2")},
        {"text": _tool_call("calculator", {"expression": "2 * 3"})},
        {"text": _final("等于 6")},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    loop.run_turn(session, "1+1 等于几")
    result = loop.run_turn(session, "再乘 3 呢？")
    assert result.final_text == "等于 6"
    second_turn_messages = _chat_calls(llm)[2]["messages"]
    tool_msgs = [m for m in second_turn_messages if m.role == "tool"]
    assert tool_msgs and '"result": 2' in tool_msgs[0].content


def test_parse_repair_succeeds_without_consuming_step(loop_factory):
    loop, llm, session, store, _ = loop_factory(
        [{"text": "<thought>坏了</thought><tool_call>{bad</tool_call>"}, {"text": _final("修好了")}]
    )
    result = loop.run_turn(session, "hi")
    assert result.final_text == "修好了"
    assert result.steps == 1
    assert not any(m.content.startswith("[format_error]") for m in session.messages)
    assert not any("<tool_call>{bad" in m.content for m in session.messages)
    repair_request = _chat_calls(llm)[1]["messages"]
    assert any(m.content.startswith("[format_error]") for m in repair_request)
    types = [e["type"] for e in read_trace(loop.cfg.data_dir, session.session_id)]
    assert types.count("parse_error") == 1
    assert len(_chat_calls(llm)) == 2


def test_parse_repair_exhausted_returns_fallback(loop_factory):
    script = [
        {"text": "<tool_call>{bad1</tool_call>"},
        {"text": "<tool_call>{bad2</tool_call>"},
        {"text": "<tool_call>{bad3</tool_call>"},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    result = loop.run_turn(session, "hi")
    assert "格式异常" in result.final_text
    assert result.steps == 1
    events = [e for e in read_trace(loop.cfg.data_dir, session.session_id) if e["type"] == "parse_error"]
    assert len(events) == 3
    assert len(_chat_calls(llm)) == 3


def test_tool_argument_error_fed_back_then_corrected(loop_factory):
    script = [
        {"text": _tool_call("calculator", {"expression": 123})},
        {"text": _tool_call("calculator", {"expression": "123"})},
        {"text": _final("123")},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    result = loop.run_turn(session, "算 123")
    assert result.final_text == "123"
    assert result.steps == 3
    tool_msgs = [m for m in session.messages if m.role == "tool"]
    assert len(tool_msgs) == 2
    assert '"ok": false' in tool_msgs[0].content and "参数校验失败" in tool_msgs[0].content
    assert '"ok": true' in tool_msgs[1].content
    types = [e["type"] for e in read_trace(loop.cfg.data_dir, session.session_id)]
    assert "tool_error" in types and "tool_result" in types


def test_unknown_tool_fed_back(loop_factory):
    loop, llm, session, store, _ = loop_factory(
        [{"text": _tool_call("no_such_tool", {})}, {"text": _final("抱歉，没有这个工具")}]
    )
    result = loop.run_turn(session, "用不存在的工具")
    assert result.final_text == "抱歉，没有这个工具"
    tool_msg = next(m for m in session.messages if m.role == "tool")
    assert "未知工具" in tool_msg.content and "可用工具" in tool_msg.content
    types = [e["type"] for e in read_trace(loop.cfg.data_dir, session.session_id)]
    assert "tool_error" in types


def test_tool_exception_is_captured(loop_factory):
    registry = load_builtin_tools()

    def boom(args, ctx):
        raise RuntimeError("炸了")

    registry.register(ToolSpec("boom", "会抛异常的工具", {"type": "object", "properties": {}}, boom))
    loop, llm, session, store, _ = loop_factory(
        [{"text": _tool_call("boom", {})}, {"text": _final("工具挂了，已说明")}], registry=registry
    )
    result = loop.run_turn(session, "调用 boom")
    assert result.final_text == "工具挂了，已说明"
    tool_msg = next(m for m in session.messages if m.role == "tool")
    assert "工具执行异常" in tool_msg.content


def test_max_steps_triggers_forced_final(loop_factory):
    script = [
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"text": _final("收尾回答")},
    ]
    loop, llm, session, store, _ = loop_factory(script, max_steps=2)
    result = loop.run_turn(session, "无限调用工具")
    assert result.truncated is True
    assert result.stopped_reason == "max_steps"
    assert result.steps == 2
    assert result.final_text == "收尾回答"
    forced_call = _chat_calls(llm)[-1]
    assert forced_call["tools"] is None
    assert forced_call["messages"][-1].content.startswith("[system_note]")
    types = [e["type"] for e in read_trace(loop.cfg.data_dir, session.session_id)]
    assert types[-1] == "turn_end"


def test_max_steps_forced_final_falls_back_when_model_still_calls_tool(loop_factory):
    script = [
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"text": _tool_call("calculator", {"expression": "1+1"})},
    ]
    loop, llm, session, store, _ = loop_factory(script, max_steps=2)
    result = loop.run_turn(session, "继续调工具")
    assert result.truncated is True
    assert "最大轮次限制" in result.final_text


def test_retryable_llm_error_then_success(loop_factory):
    script = [
        {"error": {"message": "rate limited", "retryable": True}},
        {"text": _final("重试成功")},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    result = loop.run_turn(session, "hi")
    assert result.final_text == "重试成功"
    assert len(_chat_calls(llm)) == 2
    events = read_trace(loop.cfg.data_dir, session.session_id)
    retry_events = [e for e in events if e["type"] == "retry"]
    assert len(retry_events) == 1 and retry_events[0]["payload"]["attempt"] == 1


def test_non_retryable_llm_error_preserves_session(loop_factory):
    script = [{"error": {"message": "bad key", "retryable": False}}]
    loop, llm, session, store, _ = loop_factory(script)
    result = loop.run_turn(session, "hi")
    assert result.stopped_reason == "llm_error"
    assert "bad key" in result.error
    assert "调用模型失败" in result.final_text
    assert session.messages == []
    events = read_trace(loop.cfg.data_dir, session.session_id)
    assert events[-1]["type"] == "turn_end"
    assert events[-1]["payload"]["stopped_reason"] == "llm_error"
    reloaded = store.load(session.session_id)
    assert reloaded.messages == []


def test_trace_event_sequence(loop_factory):
    script = [{"text": _tool_call("calculator", {"expression": "2+2"})}, {"text": _final("4")}]
    loop, llm, session, store, _ = loop_factory(script)
    loop.run_turn(session, "2+2")
    events = read_trace(loop.cfg.data_dir, session.session_id)
    assert [e["type"] for e in events] == [
        "memory_recall",
        "llm_request",
        "llm_response",
        "tool_call",
        "tool_result",
        "llm_request",
        "llm_response",
        "memory_extract",
        "turn_end",
    ]
    llm_response = events[2]["payload"]
    assert {"latency_ms", "first_token_ms", "chunks", "text_preview"} <= set(llm_response)
    assert events[3]["payload"]["name"] == "calculator"
    assert events[3]["payload"]["arguments"] == {"expression": "2+2"}
    assert events[-1]["payload"]["stopped_reason"] == "final"


def test_two_sessions_are_isolated(loop_factory):
    script = [
        {"text": _tool_call("todo", {"action": "add", "content": "窗口1待办"})},
        {"text": _final("已记录")},
        {"text": _tool_call("todo", {"action": "list"})},
        {"text": _final("暂无待办")},
    ]
    loop, llm, session_a, store, _ = loop_factory(script)
    session_b = store.create("窗口2")
    loop.run_turn(session_a, "记个待办：窗口1待办")
    loop.run_turn(session_b, "看看待办")
    assert [t["content"] for t in session_a.todo_state] == ["窗口1待办"]
    assert session_b.todo_state == []
    assert [m.role for m in session_a.messages] == ["user", "assistant", "tool", "assistant"]
    assert [m.role for m in session_b.messages] == ["user", "assistant", "tool", "assistant"]
    assert "窗口1待办" in session_a.messages[0].content
    assert "看看待办" in session_b.messages[0].content
    tool_b = next(m for m in session_b.messages if m.role == "tool")
    assert '"todos": []' in tool_b.content
    trace_files = sorted(p.name for p in (loop.cfg.data_dir / "traces").glob("*.jsonl"))
    assert trace_files == sorted([f"{session_a.session_id}.jsonl", f"{session_b.session_id}.jsonl"])


def test_streaming_deltas_and_first_token_recorded(loop_factory):
    text = _final("这是一个比较长的最终回答，用于验证流式输出会被切成多个分块")
    loop, llm, session, store, _ = loop_factory([{"text": text}], chunk_size=5)
    chunks: list[str] = []
    result = loop.run_turn(session, "hi", on_delta=chunks.append)
    assert result.final_text.startswith("这是一个比较长")
    assert len(chunks) > 1
    assert "".join(chunks) == text
    events = read_trace(loop.cfg.data_dir, session.session_id)
    llm_response = next(e for e in events if e["type"] == "llm_response")
    assert llm_response["payload"]["chunks"] == len(chunks)
    assert llm_response["payload"]["first_token_ms"] == 0


def test_memory_recall_injected_and_new_memory_extracted(loop_factory):
    script = [
        {"purpose": "memory", "text": '[{"text": "用户喜欢用 Python", "tags": ["偏好"]}]'},
        {"text": _final("你好小明")},
    ]
    loop, llm, session, store, memory_store = loop_factory(script)
    memory_store.add([MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名"], created_at=1.0)])
    result = loop.run_turn(session, "你还记得我吗？我叫小明，做后端开发")
    assert result.final_text == "你好小明"
    chat_call = _chat_calls(llm)[0]
    system = chat_call["messages"][0].content
    assert "## 相关长期记忆" in system and "用户名叫小明" in system
    events = read_trace(loop.cfg.data_dir, session.session_id)
    recall_event = next(e for e in events if e["type"] == "memory_recall")
    assert "m1" in recall_event["payload"]["hit_ids"]
    texts = [item.text for item in memory_store.load()]
    assert "用户名叫小明，做后端开发" in texts and "用户喜欢用 Python" in texts


def test_native_mode_tool_calls(loop_factory):
    script = [
        {"text": "查天气", "native_tool_calls": [{"id": "call_n1", "name": "weather", "arguments": {"city": "广州"}}]},
        {"text": "广州今天多云转阵雨"},
    ]
    loop, llm, session, store, _ = loop_factory(script, mode="native")
    result = loop.run_turn(session, "广州天气")
    assert result.final_text == "广州今天多云转阵雨"
    assert result.steps == 2
    assistant_tool_msg = session.messages[1]
    assert assistant_tool_msg.extra["tool_calls"][0]["id"] == "call_n1"
    assert session.messages[2].role == "tool" and session.messages[2].tool_call_id == "call_n1"
    sent_tools = _chat_calls(llm)[0]["tools"]
    assert sent_tools and all(t["type"] == "function" and t["function"]["name"] for t in sent_tools)


def test_memory_recalled_once_and_reused_across_steps(loop_factory):
    script = [{"text": _tool_call("calculator", {"expression": "1+1"})}, {"text": _final("2")}]
    loop, llm, session, store, memory_store = loop_factory(script)
    memory_store.add([MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名"], created_at=1.0)])
    result = loop.run_turn(session, "小明帮我算 1+1")
    assert result.final_text == "2"
    events = read_trace(loop.cfg.data_dir, session.session_id)
    assert sum(1 for e in events if e["type"] == "memory_recall") == 1
    chat_calls = _chat_calls(llm)
    assert len(chat_calls) == 2
    for call in chat_calls:
        assert "用户名叫小明" in call["messages"][0].content


def test_mid_stream_failure_retried_end_to_end(cfg_factory):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            def broken():
                yield _sse_bytes({"choices": [{"delta": {"content": "<thought>先"}}]})
                raise httpx.ReadError("connection dropped")

            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=broken())
        body = _sse_bytes(
            {"choices": [{"delta": {"content": "<thought>想好了</thought>"}}]},
            {"choices": [{"delta": {"content": "<final>答案</final>"}}]},
            "[DONE]",
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    cfg = cfg_factory(stream=True, memory_enabled=False)
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))
    store = SessionStore(cfg.data_dir, cfg.user)
    loop = AgentLoop(
        cfg,
        client,
        load_builtin_tools(),
        store,
        MemoryStore(cfg.data_dir, cfg.user),
        sleep_fn=lambda seconds: None,
    )
    session = store.create("flaky")
    deltas: list[str] = []
    result = loop.run_turn(session, "hi", on_delta=deltas.append)
    assert result.stopped_reason == "final" and result.final_text == "答案"
    assert calls["n"] == 2
    events = read_trace(cfg.data_dir, session.session_id)
    types = [event["type"] for event in events]
    assert types.count("retry") == 1
    assert types.count("llm_request") == 2
    assert "先" in "".join(deltas)


def test_second_turn_after_repair_does_not_carry_format_error(loop_factory):
    script = [
        {"text": "<tool_call>{bad</tool_call>"},
        {"text": _final("第一轮好了")},
        {"text": _final("第二轮好了")},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    loop.run_turn(session, "第一问")
    loop.run_turn(session, "第二问")
    third_call_messages = _chat_calls(llm)[2]["messages"]
    assert not any("[format_error]" in m.content for m in third_call_messages)
    assert not any("<tool_call>{bad" in m.content for m in third_call_messages)
    assert not any("[format_error]" in m.content for m in session.messages)


def test_failed_turn_rolls_back_tool_messages(loop_factory):
    script = [
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"error": {"message": "bad key", "retryable": False}},
    ]
    loop, llm, session, store, _ = loop_factory(script)
    result = loop.run_turn(session, "算 1+1")
    assert result.stopped_reason == "llm_error"
    assert session.messages == []
    assert store.load(session.session_id).messages == []


def test_max_steps_with_repairs_and_forced_final_respects_call_limit(loop_factory):
    script = [
        {"text": "<tool_call>{bad1</tool_call>"},
        {"text": "<tool_call>{bad2</tool_call>"},
        {"text": _tool_call("calculator", {"expression": "1+1"})},
        {"text": _final("收尾")},
    ]
    loop, llm, session, store, _ = loop_factory(script, max_steps=1)
    result = loop.run_turn(session, "算 1+1")
    assert result.stopped_reason == "max_steps" and result.truncated is True
    assert len(_chat_calls(llm)) == 4
    assert len(_chat_calls(llm)) <= loop.cfg.max_steps + 3


def test_memory_recall_fallback_recorded_in_trace(loop_factory):
    loop, llm, session, store, memory_store = loop_factory([{"text": _final("你叫小明")}])
    memory_store.add([MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名"], created_at=1.0)])
    result = loop.run_turn(session, "你还记得我是谁吗？")
    assert result.final_text == "你叫小明"
    events = read_trace(loop.cfg.data_dir, session.session_id)
    recall_event = next(e for e in events if e["type"] == "memory_recall")
    assert recall_event["payload"]["recall_fallback"] is True
    assert recall_event["payload"]["hit_ids"] == ["m1"]
    assert "用户名叫小明" in _chat_calls(llm)[0]["messages"][0].content
