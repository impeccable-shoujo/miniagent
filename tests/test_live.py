"""真实模型冒烟测试：默认跳过，设置 LLM_API_KEY 后用 `pytest -m live` 运行。"""

from __future__ import annotations

import os

import pytest

from miniagent.config import Config
from miniagent.llm import OpenAICompatClient
from miniagent.loop import AgentLoop
from miniagent.memory import MemoryStore
from miniagent.session import SessionStore
from miniagent.tools import load_builtin_tools

pytestmark = pytest.mark.live

requires_key = pytest.mark.skipif(not os.environ.get("LLM_API_KEY"), reason="需要真实 LLM_API_KEY")


def _build_loop(tmp_path, *, stream: bool = False):
    cfg = Config.from_env()
    cfg.data_dir = tmp_path / "data"
    cfg.memory_enabled = False
    cfg.stream = stream
    store = SessionStore(cfg.data_dir, cfg.user)
    loop = AgentLoop(cfg, OpenAICompatClient(cfg), load_builtin_tools(), store, MemoryStore(cfg.data_dir, cfg.user))
    return loop, store.create("live")


@requires_key
def test_live_direct_reply(tmp_path):
    loop, session = _build_loop(tmp_path)
    result = loop.run_turn(session, "请只回复两个字：你好")
    assert result.stopped_reason == "final"
    assert result.final_text.strip()


@requires_key
def test_live_calculator_tool(tmp_path):
    loop, session = _build_loop(tmp_path)
    result = loop.run_turn(session, "请使用 calculator 工具计算 12 * 34，然后告诉我结果")
    assert result.stopped_reason == "final"
    assert "408" in result.final_text


@requires_key
def test_live_streaming_reply(tmp_path):
    loop, session = _build_loop(tmp_path, stream=True)
    chunks: list[str] = []
    result = loop.run_turn(session, "请只回复四个字：流式成功", on_delta=chunks.append)
    assert result.stopped_reason == "final"
    assert result.final_text.strip()
    assert chunks
    assert result.final_text.strip() in "".join(chunks)
