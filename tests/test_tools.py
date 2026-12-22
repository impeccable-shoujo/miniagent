from __future__ import annotations

from pathlib import Path

from miniagent.tools import ToolContext, ToolSpec, load_builtin_tools


def _ctx(tmp_path: Path, todos: list | None = None) -> ToolContext:
    return ToolContext(session_id="s_test", todo_state=todos if todos is not None else [], data_dir=tmp_path)


def test_calculator_precedence_and_functions(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path)
    r1 = reg.execute("calculator", {"expression": "1 + 2 * 3"}, ctx)
    assert r1.ok and r1.data["result"] == 7
    r2 = reg.execute("calculator", {"expression": "sqrt(16) + round(3.6) + max(1, 5)"}, ctx)
    assert r2.ok and r2.data["result"] == 13
    r3 = reg.execute("calculator", {"expression": "6 / 3"}, ctx)
    assert r3.data["result"] == 2 and isinstance(r3.data["result"], int)


def test_calculator_division_by_zero(tmp_path):
    r = load_builtin_tools().execute("calculator", {"expression": "1 / 0"}, _ctx(tmp_path))
    assert not r.ok and "除数" in r.error


def test_calculator_rejects_dangerous_syntax(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path)
    for expr in ["().__class__", "__import__('os')", "[1, 2]", "lambda: 1", "open('x')"]:
        r = reg.execute("calculator", {"expression": expr}, ctx)
        assert not r.ok, expr


def test_calculator_power_limit(tmp_path):
    r = load_builtin_tools().execute("calculator", {"expression": "10 ** 1000"}, _ctx(tmp_path))
    assert not r.ok and "过大" in r.error


def test_calculator_rejects_non_real_and_invalid_power_results(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path)
    for expr in ["(-1) ** 0.5", "(-8) ** (1/3)"]:
        r = reg.execute("calculator", {"expression": expr}, ctx)
        assert not r.ok and "实数" in r.error, expr
    r = reg.execute("calculator", {"expression": "0 ** -1"}, ctx)
    assert not r.ok and "除数" in r.error
    r = reg.execute("calculator", {"expression": "1e309"}, ctx)
    assert not r.ok and "范围" in r.error


def test_calculator_constants_and_unary_ops(tmp_path):
    r = load_builtin_tools().execute("calculator", {"expression": "abs(-3) + floor(1.8) + ceil(1.2) + pow(2, 3) + min(3, 1, 2)"}, _ctx(tmp_path))
    assert r.ok and r.data["result"] == 15
    r2 = load_builtin_tools().execute("calculator", {"expression": "-2 + +5"}, _ctx(tmp_path))
    assert r2.ok and r2.data["result"] == 3


def test_search_hit(tmp_path):
    r = load_builtin_tools().execute("search", {"query": "上下文压缩", "top_k": 2}, _ctx(tmp_path))
    assert r.ok
    assert 1 <= len(r.data["results"]) <= 2
    assert any("上下文" in item["title"] or "压缩" in item["title"] for item in r.data["results"])
    assert r.data["results"][0]["score"] > 0


def test_search_no_result(tmp_path):
    r = load_builtin_tools().execute("search", {"query": "zzzzqqqqxxxx"}, _ctx(tmp_path))
    assert r.ok and r.data["results"] == [] and r.data["total"] == 0
    assert "未找到" in r.data.get("note", "")


def test_weather_known_city(tmp_path):
    r = load_builtin_tools().execute("weather", {"city": "广州"}, _ctx(tmp_path))
    assert r.ok and r.data["city"] == "广州" and "condition" in r.data
    r2 = load_builtin_tools().execute("weather", {"city": "广州市"}, _ctx(tmp_path))
    assert r2.ok and r2.data["city"] == "广州"


def test_weather_unknown_city(tmp_path):
    r = load_builtin_tools().execute("weather", {"city": "火星"}, _ctx(tmp_path))
    assert not r.ok and "未收录" in r.error and r.hint


def test_todo_full_flow(tmp_path):
    reg = load_builtin_tools()
    todos: list[dict] = []
    ctx = _ctx(tmp_path, todos)
    add = reg.execute("todo", {"action": "add", "content": "明天带伞"}, ctx)
    assert add.ok and add.data["todos"][0]["id"] == "t1"
    add2 = reg.execute("todo", {"action": "add", "content": "买牛奶"}, ctx)
    assert add2.data["todos"][1]["id"] == "t2"
    listed = reg.execute("todo", {"action": "list"}, ctx)
    assert len(listed.data["todos"]) == 2
    done = reg.execute("todo", {"action": "done", "todo_id": "t1"}, ctx)
    assert done.ok and done.data["todos"][0]["done"] is True
    removed = reg.execute("todo", {"action": "remove", "todo_id": "t2"}, ctx)
    assert removed.ok and len(removed.data["todos"]) == 1


def test_todo_done_is_idempotent(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path, [{"id": "t1", "content": "x", "done": False, "created_at": 0}])
    r1 = reg.execute("todo", {"action": "done", "todo_id": "t1"}, ctx)
    r2 = reg.execute("todo", {"action": "done", "todo_id": "t1"}, ctx)
    assert r1.ok and r2.ok and ctx.todo_state[0]["done"] is True


def test_todo_missing_params(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path)
    assert not reg.execute("todo", {"action": "add"}, ctx).ok
    assert not reg.execute("todo", {"action": "done"}, ctx).ok
    r = reg.execute("todo", {"action": "done", "todo_id": "t99"}, ctx)
    assert not r.ok and "不存在" in r.error


def test_todo_isolated_per_context(tmp_path):
    reg = load_builtin_tools()
    ctx_a = _ctx(tmp_path)
    ctx_b = _ctx(tmp_path)
    reg.execute("todo", {"action": "add", "content": "窗口1的待办"}, ctx_a)
    listed_b = reg.execute("todo", {"action": "list"}, ctx_b)
    assert listed_b.ok and listed_b.data["todos"] == []


def test_read_docs_list_and_read(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path)
    listed = reg.execute("read_docs", {}, ctx)
    assert listed.ok and "miniagent_intro.md" in listed.data["docs"]
    read = reg.execute("read_docs", {"doc_name": "miniagent_intro.md"}, ctx)
    assert read.ok and "MiniAgent" in read.data["content"] and read.data["truncated"] is False


def test_read_docs_rejects_path_traversal(tmp_path):
    reg = load_builtin_tools()
    ctx = _ctx(tmp_path)
    for name in ["../search_corpus.json", "..\\..\\etc\\passwd", "sub/doc.md", "/etc/passwd"]:
        r = reg.execute("read_docs", {"doc_name": name}, ctx)
        assert not r.ok, name


def test_read_docs_missing_file(tmp_path):
    r = load_builtin_tools().execute("read_docs", {"doc_name": "nope.md"}, _ctx(tmp_path))
    assert not r.ok and "不存在" in r.error and r.hint


def test_builtin_tool_names():
    assert set(load_builtin_tools().names()) == {"calculator", "search", "weather", "todo", "read_docs"}
