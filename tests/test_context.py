from __future__ import annotations

from miniagent.context import (
    build_messages,
    build_system_prompt,
    compact_now,
    estimate_tokens,
    hard_truncate,
    maybe_compress,
    tokenize,
)
from miniagent.llm import ScriptedLLM
from miniagent.memory import MemoryItem
from miniagent.session import Message, Session
from miniagent.tools import load_builtin_tools
from miniagent.trace import Tracer, read_trace


def _session(turns: int, *, text_len: int = 60, tool_turns: int = 0) -> Session:
    session = Session(session_id="s_ctx", title="ctx")
    for i in range(turns):
        session.messages.append(Message(role="user", content=f"第{i}轮问题：" + "问" * text_len))
        if i < tool_turns:
            session.messages.append(
                Message(
                    role="assistant",
                    content=f'<tool_call>{{"name": "calculator", "arguments": {{"expression": "{i}+1"}}}}</tool_call>',
                )
            )
            session.messages.append(Message(role="tool", name="calculator", content='{"ok": true, "data": {"result": 1}}'))
            session.messages.append(Message(role="assistant", content="<final>" + "答" * text_len + "</final>"))
        else:
            session.messages.append(Message(role="assistant", content="<final>" + "答" * text_len + "</final>"))
    return session


def test_estimate_tokens_and_tokenize():
    assert estimate_tokens("") == 0
    assert estimate_tokens("你好") == 2
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("你好abcd") == 3
    tokens = tokenize("你好，World 2026")
    assert {"你好", "world", "2026"} <= tokens


def test_no_compression_under_threshold(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=6000)
    session = _session(3)
    tracer = Tracer(cfg.data_dir, session.session_id)
    llm = ScriptedLLM([])
    assert maybe_compress(session, cfg, llm, tracer, base_tokens=0) is False
    assert session.summary == "" and session.summarized_until == 0


def test_compression_over_threshold_by_turn_boundary(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=300)
    session = _session(8)
    tracer = Tracer(cfg.data_dir, session.session_id)
    llm = ScriptedLLM([{"purpose": "compress", "text": "这是摘要"}])
    assert maybe_compress(session, cfg, llm, tracer, base_tokens=0) is True
    assert session.summary == "这是摘要"
    assert 0 < session.summarized_until < len(session.messages)
    assert session.messages[session.summarized_until].role == "user"
    assert len(session.messages) - session.summarized_until >= 4
    events = [e for e in read_trace(cfg.data_dir, session.session_id) if e["type"] == "compression"]
    assert events and events[-1]["payload"]["method"] == "llm"
    assert events[-1]["payload"]["summarized_count"] == session.summarized_until


def test_compression_falls_back_to_extractive(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=300)
    session = _session(8)
    tracer = Tracer(cfg.data_dir, session.session_id)
    llm = ScriptedLLM([])
    assert maybe_compress(session, cfg, llm, tracer, base_tokens=0) is True
    assert "早期消息" in session.summary
    events = [e for e in read_trace(cfg.data_dir, session.session_id) if e["type"] == "compression"]
    assert events[0]["payload"]["method"] == "extractive"


def test_compression_never_splits_tool_pairs(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=400)
    session = _session(8, tool_turns=7)
    tracer = Tracer(cfg.data_dir, session.session_id)
    llm = ScriptedLLM([{"purpose": "compress", "text": "摘要"}])
    assert maybe_compress(session, cfg, llm, tracer, base_tokens=0) is True
    kept = session.messages[session.summarized_until :]
    assert kept[0].role == "user"
    for idx, msg in enumerate(kept):
        if msg.role == "tool":
            assert any(m.role == "assistant" and "<tool_call>" in m.content for m in kept[:idx])


def test_hard_truncate_limits_single_long_message(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=100)
    session = Session(session_id="s_trunc", title="trunc")
    session.messages.append(Message(role="user", content="a" * 1000))
    assert hard_truncate(session, cfg, base_tokens=0) is True
    assert session.messages[0].content.endswith("…[已截断]")
    assert len(session.messages[0].content) < 1000


def test_compact_now_compresses_old_turns_keeping_recent(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=6000)
    session = _session(6)
    tracer = Tracer(cfg.data_dir, session.session_id)
    llm = ScriptedLLM([{"purpose": "compress", "text": "手动摘要"}])
    assert compact_now(session, cfg, llm, tracer, base_tokens=0, keep_recent=4) is True
    assert session.summary == "手动摘要"
    assert session.messages[session.summarized_until].role == "user"
    assert len(session.messages) - session.summarized_until >= 4


def test_build_messages_injection_order(cfg_factory):
    cfg = cfg_factory()
    session = _session(2)
    session.summary = "会话摘要内容"
    memory_items = [MemoryItem(id="m1", text="用户叫小明", tags=["姓名"], created_at=1.0)]
    messages = build_messages(session, memory_items, cfg, load_builtin_tools())
    system = messages[0].content
    assert messages[0].role == "system"
    assert system.find("### calculator") < system.find("## 相关长期记忆") < system.find("## 本会话摘要")
    assert "用户叫小明" in system and "会话摘要内容" in system
    assert [m.content for m in messages[1:]] == [m.content for m in session.messages]


def test_hard_truncate_converges_within_single_turn(tmp_path, cfg_factory):
    cfg = cfg_factory(context_budget=500)
    session = Session(session_id="s_one", title="one")
    session.messages.append(Message(role="user", content="帮我分析一下这些数据"))
    for i in range(4):
        session.messages.append(
            Message(
                role="assistant",
                content=f'<tool_call>{{"name": "search", "arguments": {{"query": "q{i}"}}}}</tool_call>',
            )
        )
        session.messages.append(Message(role="tool", name="search", content="数" * 1200))
    session.messages.append(Message(role="assistant", content="<final>完成</final>"))
    tracer = Tracer(cfg.data_dir, session.session_id)
    assert hard_truncate(session, cfg, base_tokens=0, tracer=tracer) is True
    total = sum(estimate_tokens(m.content) for m in session.messages) + estimate_tokens(session.summary)
    assert total <= cfg.context_budget
    assert session.summarized_until == 0
    for idx, msg in enumerate(session.messages):
        if msg.role == "tool":
            assert any(m.role == "assistant" for m in session.messages[:idx])
    assert all(m.content.count("…[已截断]") <= 1 for m in session.messages)
    events = [e for e in read_trace(cfg.data_dir, session.session_id) if e["type"] == "compression"]
    assert len(events) == 1 and events[0]["payload"]["method"] == "hard_truncate"
    assert events[0]["payload"]["after_tokens"] <= cfg.context_budget


def test_system_prompt_example_uses_single_braces(cfg_factory):
    cfg = cfg_factory()
    system = build_system_prompt(cfg, load_builtin_tools(), [], "")
    assert '<tool_call>{"name": "工具名"' in system
    assert "{{" not in system
