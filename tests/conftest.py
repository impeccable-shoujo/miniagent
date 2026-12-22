from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from miniagent.config import Config
from miniagent.llm import ScriptedLLM
from miniagent.loop import AgentLoop
from miniagent.memory import MemoryStore
from miniagent.session import SessionStore
from miniagent.tools import load_builtin_tools


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def cfg_factory(data_dir):
    def _make(**overrides):
        cfg = Config(
            data_dir=data_dir,
            api_key="test-key",
            stream=True,
            memory_enabled=True,
            max_steps=4,
            context_budget=6000,
        )
        for key, value in overrides.items():
            setattr(cfg, key, value)
        return cfg

    return _make


@pytest.fixture
def loop_factory(cfg_factory):
    def _make(script, *, chunk_size=16, registry=None, **overrides):
        cfg = cfg_factory(**overrides)
        llm = ScriptedLLM(script, chunk_size=chunk_size)
        registry = registry or load_builtin_tools()
        store = SessionStore(cfg.data_dir, cfg.user)
        memory_store = MemoryStore(cfg.data_dir, cfg.user)
        loop = AgentLoop(cfg, llm, registry, store, memory_store, sleep_fn=lambda seconds: None)
        session = store.create("test-session")
        return loop, llm, session, store, memory_store

    return _make
