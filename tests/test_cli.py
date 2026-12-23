from __future__ import annotations

import io

from miniagent.__main__ import main
from miniagent.cli import Console, StreamPrinter, handle_command, run_chat, run_doctor, run_one_turn
from miniagent.session import Message
from miniagent.tools import ToolResult


def _console(color: bool = False):
    buf = io.StringIO()
    return Console(stream=buf, color=color), buf


def test_stream_printer_thought_tool_final_across_chunks():
    console, buf = _console(color=True)
    printer = StreamPrinter(console)
    text = (
        "<thought>先想一想</thought>\n"
        '<tool_call>{"name": "calculator", "arguments": {"expression": "1+1"}}</tool_call>\n'
        "<final>答案是 2</final>"
    )
    for i in range(0, len(text), 3):
        printer.on_delta(text[i : i + 3])
    printer.finish()
    out = buf.getvalue()
    assert "先想一想" in out
    assert "答案是 2" in out
    assert "<thought>" not in out and "<final>" not in out
    assert "<tool_call>" not in out and "calculator" not in out
    assert printer.printed_answer is True


def test_stream_printer_plain_text_without_tags():
    console, buf = _console(color=True)
    printer = StreamPrinter(console)
    printer.on_delta("直接回答")
    printer.on_delta("没有标签")
    printer.finish()
    out = buf.getvalue()
    assert "直接回答没有标签" in out
    assert printer.printed_answer is True


def test_console_non_tty_prefixes():
    console, buf = _console(color=False)
    console.info("note")
    console.answer("hi")
    console.error("bad")
    console.tool_call("weather", {"city": "广州"})
    console.tool_result("weather", ToolResult(ok=True, data={}, text='{"ok": true}'))
    console.tool_error("weather", ToolResult(ok=False, error="未收录", hint="支持城市"))
    out = buf.getvalue()
    assert "[info] note\n" in out
    assert "[answer] hi\n" in out
    assert "[error] bad\n" in out
    assert '[tool] weather({"city": "广州"})\n' in out
    assert "[result] weather: " in out
    assert "[error] weather: 未收录（支持城市）\n" in out


def test_repl_session_commands(loop_factory):
    loop, llm, session, store, _ = loop_factory([])
    cfg = loop.cfg
    console, buf = _console(color=False)
    first_id = session.session_id

    keep, session = handle_command("/new 窗口2", session, store, loop, console, cfg)
    assert keep and session.title == "窗口2" and session.session_id != first_id
    second_id = session.session_id

    handle_command("/sessions", session, store, loop, console, cfg)
    out = buf.getvalue()
    assert first_id in out and second_id in out and "窗口2" in out

    handle_command(f"/switch {first_id}", session, store, loop, console, cfg)
    _, session = handle_command(f"/switch {first_id}", session, store, loop, console, cfg)
    assert session.session_id == first_id

    handle_command("/rename 改过的名字", session, store, loop, console, cfg)
    assert session.title == "改过的名字"

    session.messages.append(Message(role="user", content="历史消息内容"))
    handle_command("/history 5", session, store, loop, console, cfg)
    assert "历史消息内容" in buf.getvalue()

    handle_command("/help", session, store, loop, console, cfg)
    assert "/switch" in buf.getvalue()
    keep, _ = handle_command("/exit", session, store, loop, console, cfg)
    assert keep is False


def test_compact_command(loop_factory):
    loop, llm, session, store, _ = loop_factory([{"purpose": "compress", "text": "手动摘要"}])
    for i in range(6):
        session.messages.append(Message(role="user", content=f"第{i}轮问题：" + "问" * 40))
        session.messages.append(Message(role="assistant", content="<final>" + "答" * 40 + "</final>"))
    store.save(session)
    console, buf = _console(color=False)
    keep, session = handle_command("/compact", session, store, loop, console, loop.cfg)
    assert keep is True
    assert session.summary == "手动摘要"
    assert "已压缩上下文" in buf.getvalue()


def test_doctor_masks_key_and_lists_tools(tmp_path, cfg_factory):
    cfg = cfg_factory(api_key="sk-secret-12345678", data_dir=tmp_path / "data")
    console, buf = _console(color=False)
    assert run_doctor(cfg, console) == 0
    out = buf.getvalue()
    assert "sk-secret-12345678" not in out
    assert "sk-****5678" in out
    for name in ["calculator", "search", "weather", "todo", "read_docs"]:
        assert name in out


def test_run_one_turn_streams_answer_once(loop_factory):
    loop, llm, session, store, _ = loop_factory([{"text": "<thought>想</thought><final>流式回答</final>"}], chunk_size=3)
    console, buf = _console(color=False)
    result = run_one_turn(loop, session, "hi", loop.cfg, console)
    out = buf.getvalue()
    assert result.final_text == "流式回答"
    assert out.count("流式回答") == 1
    assert "[answer]" not in out


def test_main_run_mock_offline(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    code = main(["run", "算一下 1 + 2", "--llm", "mock", "--data-dir", str(tmp_path / "data"), "--no-stream"])
    out = capsys.readouterr().out
    assert code == 0
    assert "3" in out
    assert len(list((tmp_path / "data" / "sessions" / "default").glob("s_*.json"))) == 1


def test_history_zero_shows_nothing(loop_factory):
    loop, llm, session, store, _ = loop_factory([])
    session.messages.append(Message(role="user", content="不应显示的历史"))
    console, buf = _console(color=False)
    handle_command("/history 0", session, store, loop, console, loop.cfg)
    assert "不应显示的历史" not in buf.getvalue()


def test_trace_zero_and_negative_show_no_events(loop_factory):
    loop, llm, session, store, _ = loop_factory([{"text": "<thought>想</thought><final>好</final>"}])
    loop.run_turn(session, "hi")
    console, buf = _console(color=False)
    handle_command("/trace 0", session, store, loop, console, loop.cfg)
    out = buf.getvalue()
    assert "暂无 trace" in out
    assert "llm_request" not in out
    buf.truncate(0)
    buf.seek(0)
    handle_command("/trace -1", session, store, loop, console, loop.cfg)
    assert "llm_request" in buf.getvalue()


def test_switch_missing_session_reports_error(loop_factory):
    loop, llm, session, store, _ = loop_factory([])
    console, buf = _console(color=False)
    keep, current = handle_command("/switch s_missing", session, store, loop, console, loop.cfg)
    assert keep is True and current.session_id == session.session_id
    assert "不存在" in buf.getvalue()


def test_run_chat_repl_end_to_end(cfg_factory, monkeypatch):
    cfg = cfg_factory(llm_provider="mock")
    inputs = iter(["算一下 1 + 2", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))
    console, buf = _console(color=False)
    assert run_chat(cfg, console=console) == 0
    out = buf.getvalue()
    assert "3" in out and "已保存" in out
    assert len(list((cfg.data_dir / "sessions" / "default").glob("s_*.json"))) == 1


def test_main_openai_without_key_returns_2(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    code = main(["run", "hi", "--llm", "openai", "--data-dir", str(tmp_path / "data")])
    assert code == 2
    assert "LLM_API_KEY" in capsys.readouterr().out
