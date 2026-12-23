from __future__ import annotations

import json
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


def test_sessions_isolated_by_user(tmp_path):
    alice = SessionStore(tmp_path / "data", user="alice")
    bob = SessionStore(tmp_path / "data", user="bob")
    session = alice.create("alice-only")
    assert alice.dir != bob.dir
    assert bob.list() == []
    assert alice.load(session.session_id).title == "alice-only"
    with pytest.raises(SessionNotFoundError):
        bob.load(session.session_id)


def test_malformed_session_fields_raise_corrupt_error(tmp_path):
    store = SessionStore(tmp_path / "data")
    payloads = {
        "s_bad1": {"session_id": "s_bad1", "messages": ["oops"]},
        "s_bad2": {"session_id": "s_bad2", "messages": "bad"},
        "s_bad3": {"session_id": "s_bad3", "todo_state": {"a": 1}},
    }
    for name, payload in payloads.items():
        (store.dir / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(SessionCorruptError):
            store.load(name)
    assert store.list() == []
    assert len(store.warnings) == 3


def test_user_identifier_cannot_escape_data_dir(tmp_path):
    store = SessionStore(tmp_path / "data", user="../../evil")
    assert store.dir.resolve().is_relative_to((tmp_path / "data").resolve())


def test_invalid_message_fields_raise_corrupt_and_skip_in_list(tmp_path):
    store = SessionStore(tmp_path / "data")
    good = store.create("正常")
    bad_payloads = {
        "s_num": {"session_id": "s_num", "messages": [{"role": "user", "content": 123}]},
        "s_list": {"session_id": "s_list", "messages": [{"role": "user", "content": ["x"]}]},
        "s_dict": {"session_id": "s_dict", "messages": [{"role": "user", "content": {"a": 1}}]},
        "s_role": {"session_id": "s_role", "messages": [{"role": "hacker", "content": "hi"}]},
    }
    for name, payload in bad_payloads.items():
        (store.dir / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(SessionCorruptError):
            store.load(name)
    metas = store.list()
    assert [m.session_id for m in metas] == [good.session_id]
    assert len(store.warnings) == len(bad_payloads)


def test_null_content_is_normalized_to_empty_string(tmp_path):
    store = SessionStore(tmp_path / "data")
    payload = {"session_id": "s_null", "messages": [{"role": "user", "content": None}]}
    (store.dir / "s_null.json").write_text(json.dumps(payload), encoding="utf-8")
    loaded = store.load("s_null")
    assert loaded.messages[0].content == ""
