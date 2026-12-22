from __future__ import annotations

import time

import pytest

from miniagent.errors import SessionCorruptError, SessionNotFoundError
from miniagent.session import Message, SessionStore


def test_create_save_load_roundtrip(tmp_path):
    store = SessionStore(tmp_path / "data", user="alice")
    session = store.create("窗口1")
    assert session.session_id.startswith("s_")
    session.messages.append(Message(role="user", content="你好"))
    session.messages.append(Message(role="assistant", content="<final>你好呀</final>"))
    session.summary = "早期摘要"
    session.summarized_until = 1
    session.todo_state.append({"id": "t1", "content": "带伞", "done": False, "created_at": 1.0})
    session.turn_count = 2
    store.save(session)

    loaded = store.load(session.session_id)
    assert loaded.title == "窗口1"
    assert loaded.user == "alice"
    assert loaded.summary == "早期摘要"
    assert loaded.summarized_until == 1
    assert loaded.turn_count == 2
    assert loaded.todo_state[0]["content"] == "带伞"
    assert [m.content for m in loaded.messages] == ["你好", "<final>你好呀</final>"]


def test_list_sorted_by_updated_at(tmp_path):
    store = SessionStore(tmp_path / "data")
    first = store.create("第一个")
    time.sleep(0.02)
    second = store.create("第二个")
    metas = store.list()
    assert [m.session_id for m in metas] == [second.session_id, first.session_id]
    assert metas[0].title == "第二个"


def test_corrupt_file_skipped_in_list_and_raises_on_load(tmp_path):
    store = SessionStore(tmp_path / "data")
    good = store.create("正常")
    (store.dir / "s_broken.json").write_text("{not valid json", encoding="utf-8")
    metas = store.list()
    assert [m.session_id for m in metas] == [good.session_id]
    assert store.warnings and "s_broken" in store.warnings[0]
    with pytest.raises(SessionCorruptError):
        store.load("s_broken")


def test_atomic_save_leaves_no_tmp_and_invalid_id_rejected(tmp_path):
    store = SessionStore(tmp_path / "data")
    session = store.create("原子写")
    store.save(session)
    assert not list(store.dir.glob("*.tmp"))
    with pytest.raises(SessionNotFoundError):
        store.load("../evil")
    with pytest.raises(SessionNotFoundError):
        store.load("s_notexist")
