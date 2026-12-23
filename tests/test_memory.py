from __future__ import annotations

from miniagent.llm import ScriptedLLM
from miniagent.memory import MemoryItem, MemoryStore, extract_memories, parse_memory_items
from miniagent.trace import Tracer, read_trace


def test_add_dedupes_normalized_text(tmp_path):
    store = MemoryStore(tmp_path / "data", user="alice")
    first = store.add([MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名"], created_at=1.0)])
    assert first == 1
    dup = store.add(
        [
            MemoryItem(id="m2", text="用户名叫小明 做后端开发！", tags=[], created_at=2.0),
            MemoryItem(id="m3", text="用户喜欢喝咖啡", tags=[], created_at=3.0),
        ]
    )
    assert dup == 1
    reloaded = MemoryStore(tmp_path / "data", user="alice")
    assert len(reloaded.load()) == 2
    assert reloaded.load()[0].text == "用户名叫小明，做后端开发"


def test_recall_ranking_and_top_k(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.add(
        [
            MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名", "职业"], created_at=1.0),
            MemoryItem(id="m2", text="用户喜欢喝咖啡", tags=["偏好"], created_at=2.0),
            MemoryItem(id="m3", text="用户在广州工作", tags=["城市"], created_at=3.0),
        ]
    )
    top1 = store.recall("小明叫什么名字", top_k=1)
    assert len(top1) == 1 and "小明" in top1[0].text
    top3 = store.recall("小明叫什么名字", top_k=3)
    assert len(top3) <= 3 and "小明" in top3[0].text
    assert store.recall("zzzzqqqq", top_k=3, allow_fallback=False) == []
    assert store.recall("小明", top_k=0) == []


def test_recall_falls_back_to_recent_when_no_overlap(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.add(
        [
            MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名"], created_at=1.0),
            MemoryItem(id="m2", text="用户喜欢喝咖啡", tags=["偏好"], created_at=2.0),
        ]
    )
    outcome = store.recall_details("zzzzqqqq", top_k=3)
    assert outcome.fallback is True and outcome.method == "fallback"
    assert [item.id for item in outcome.items] == ["m2", "m1"]
    matched = store.recall_details("小明", top_k=3)
    assert matched.fallback is False and matched.method == "match"


def test_recall_natural_follow_up_questions(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.add(
        [
            MemoryItem(id="m1", text="用户名叫小明，做后端开发", tags=["姓名"], created_at=1.0),
            MemoryItem(id="m2", text="用户喜欢喝咖啡", tags=["偏好"], created_at=2.0),
        ]
    )
    name_hits = store.recall("我叫什么名字？", top_k=3)
    assert name_hits and any("小明" in item.text for item in name_hits)
    who_hits = store.recall("你还记得我是谁吗？", top_k=3)
    assert who_hits and any("小明" in item.text for item in who_hits)


def test_parse_memory_items_fenced_and_filtered():
    text = '```json\n[{"text": "用户叫小明", "tags": ["姓名"]}, {"text": "", "tags": []}, {"text": "' + "长" * 101 + '"}, "bad"]\n```'
    items = parse_memory_items(text, source_session="s_1")
    assert len(items) == 1
    assert items[0].text == "用户叫小明" and items[0].tags == ["姓名"] and items[0].source_session == "s_1"
    assert parse_memory_items("not json at all") == []
    assert parse_memory_items('{"text": "不是数组"}') == []


def test_extract_memories_success(tmp_path, cfg_factory):
    cfg = cfg_factory(memory_enabled=True)
    store = MemoryStore(cfg.data_dir, cfg.user)
    tracer = Tracer(cfg.data_dir, "s_mem")
    llm = ScriptedLLM(
        [{"purpose": "memory", "text": '```json\n[{"text": "用户名叫小明", "tags": ["姓名"]}]\n```'}]
    )
    added = extract_memories(llm, store, "s_mem", "我叫小明", "你好小明", cfg, tracer)
    assert added == 1
    items = store.load()
    assert items[0].text == "用户名叫小明" and items[0].source_session == "s_mem"
    events = [e for e in read_trace(cfg.data_dir, "s_mem") if e["type"] == "memory_extract"]
    assert events[-1]["payload"]["added"] == 1 and events[-1]["payload"]["error"] is None


def test_extract_memories_failure_is_silent(tmp_path, cfg_factory):
    cfg = cfg_factory(memory_enabled=True)
    store = MemoryStore(cfg.data_dir, cfg.user)
    tracer = Tracer(cfg.data_dir, "s_mem")
    llm = ScriptedLLM([{"purpose": "memory", "error": {"message": "boom", "retryable": False}}])
    assert extract_memories(llm, store, "s_mem", "我叫小明", "你好小明", cfg, tracer) == 0
    assert store.load() == []
    events = [e for e in read_trace(cfg.data_dir, "s_mem") if e["type"] == "memory_extract"]
    assert events[-1]["payload"]["error"] == "boom"


def test_parse_memory_items_handles_invalid_tags():
    items = parse_memory_items(
        '[{"text": "a", "tags": null}, {"text": "b", "tags": "abc"}, {"text": "c", "tags": ["偏好", "", 1, null]}]'
    )
    assert [item.text for item in items] == ["a", "b", "c"]
    assert items[0].tags == [] and items[1].tags == []
    assert items[2].tags == ["偏好", "1"]


def test_recall_punctuation_only_query_returns_empty(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.add([MemoryItem(id="m1", text="用户喜欢喝咖啡")])
    assert store.recall("，。！", top_k=3) == []


def test_memory_user_identifier_is_sanitized(tmp_path):
    store = MemoryStore(tmp_path / "data", user="../../evil")
    assert store.path.resolve().is_relative_to((tmp_path / "data" / "memory").resolve())


def test_memory_disabled_skips_llm(tmp_path, cfg_factory):
    cfg = cfg_factory(memory_enabled=False)
    store = MemoryStore(cfg.data_dir, cfg.user)
    tracer = Tracer(cfg.data_dir, "s_mem")
    llm = ScriptedLLM([])
    assert extract_memories(llm, store, "s_mem", "我叫小明", "你好", cfg, tracer) == 0
    assert llm.calls == []
