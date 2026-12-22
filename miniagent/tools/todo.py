"""todo：按 session 隔离的待办管理。"""

from __future__ import annotations

import time

from ..errors import ToolError
from . import ToolContext, ToolRegistry, ToolSpec

DESCRIPTION = "管理当前会话的待办清单，支持 add（新增）、list（查看）、done（完成）、remove（删除）"
PARAMETERS = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["add", "list", "done", "remove"]},
        "content": {"type": "string", "minLength": 1, "maxLength": 200},
        "todo_id": {"type": "string", "minLength": 1, "maxLength": 20},
    },
    "required": ["action"],
}


def _next_id(todos: list[dict]) -> str:
    biggest = 0
    for item in todos:
        raw = str(item.get("id", ""))
        if raw.startswith("t") and raw[1:].isdigit():
            biggest = max(biggest, int(raw[1:]))
    return f"t{biggest + 1}"


def run(args: dict, ctx: ToolContext) -> dict:
    action = args["action"]
    todos = ctx.todo_state
    changed = None

    if action == "add":
        content = str(args.get("content", "")).strip()
        if not content:
            raise ToolError("add 操作需要提供 content", hint='示例: {"action": "add", "content": "明天带伞"}')
        item = {"id": _next_id(todos), "content": content, "done": False, "created_at": time.time()}
        todos.append(item)
        changed = {"action": "add", "todo_id": item["id"], "content": content}
    elif action == "list":
        pass
    elif action == "done":
        todo_id = str(args.get("todo_id", "")).strip()
        if not todo_id:
            raise ToolError("done 操作需要提供 todo_id", hint="先调用 list 查看待办编号")
        target = next((item for item in todos if item.get("id") == todo_id), None)
        if target is None:
            raise ToolError(f"待办不存在: {todo_id}", hint="可先调用 list 查看现有待办")
        target["done"] = True
        changed = {"action": "done", "todo_id": todo_id}
    elif action == "remove":
        todo_id = str(args.get("todo_id", "")).strip()
        if not todo_id:
            raise ToolError("remove 操作需要提供 todo_id", hint="先调用 list 查看待办编号")
        index = next((i for i, item in enumerate(todos) if item.get("id") == todo_id), None)
        if index is None:
            raise ToolError(f"待办不存在: {todo_id}", hint="可先调用 list 查看现有待办")
        removed = todos.pop(index)
        changed = {"action": "remove", "todo_id": todo_id, "content": removed.get("content")}
    else:
        raise ToolError(f"不支持的操作: {action}")

    return {"todos": [dict(item) for item in todos], "changed": changed}


def register(registry: ToolRegistry) -> None:
    registry.register(ToolSpec("todo", DESCRIPTION, PARAMETERS, run))
