"""工具注册表与工具上下文。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..errors import ToolError, ToolRegistrationError
from ..schema import validate


@dataclass
class ToolContext:
    session_id: str
    todo_state: list[dict] = field(default_factory=list)
    data_dir: Path = Path("data")


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[dict, ToolContext], dict]


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None
    hint: str | None = None
    duration_ms: int = 0
    text: str = ""

    def to_text(self) -> str:
        if self.ok:
            body = {"ok": True, "data": self.data}
        else:
            body = {"ok": False, "error": self.error}
            if self.hint:
                body["hint"] = self.hint
        return json.dumps(body, ensure_ascii=False)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ToolRegistrationError(f"工具重复注册: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self) -> list[dict]:
        """OpenAI 兼容 tools 格式；裸的 function 字典会被服务端以 400 拒绝。"""
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                },
            }
            for spec in self._tools.values()
        ]

    def render_for_prompt(self) -> str:
        blocks = []
        for spec in self._tools.values():
            schema = json.dumps(spec.parameters, ensure_ascii=False)
            blocks.append(f"### {spec.name}\n{spec.description}\n参数 Schema: {schema}")
        return "\n\n".join(blocks)

    def execute(self, name: str, arguments: dict, ctx: ToolContext) -> ToolResult:
        spec = self.get(name)
        if spec is None:
            return self._fail(f"未知工具: {name}", hint=f"可用工具: {', '.join(self.names())}")
        errors = validate(spec.parameters, arguments)
        if errors:
            return self._fail("参数校验失败: " + "; ".join(errors))
        start = time.perf_counter()
        try:
            data = spec.handler(arguments, ctx)
        except ToolError as exc:
            result = self._fail(str(exc), hint=exc.hint)
            result.duration_ms = int((time.perf_counter() - start) * 1000)
            return result
        except Exception as exc:  # 工具内部任何异常都要转成可回灌的结果
            result = self._fail(f"工具执行异常: {exc}")
            result.duration_ms = int((time.perf_counter() - start) * 1000)
            return result
        duration_ms = int((time.perf_counter() - start) * 1000)
        try:
            result = ToolResult(ok=True, data=data, duration_ms=duration_ms)
            result.text = result.to_text()
            return result
        except (TypeError, ValueError) as exc:
            return self._fail(f"工具结果无法序列化: {exc}")

    @staticmethod
    def _fail(error: str, hint: str | None = None) -> ToolResult:
        result = ToolResult(ok=False, error=error, hint=hint)
        result.text = result.to_text()
        return result


_default_registry = ToolRegistry()


def tool(name: str, description: str, parameters: dict):
    """扩展点：新增工具只需一个 @tool 函数，主循环无需改动。"""

    def decorator(fn: Callable[[dict, ToolContext], dict]):
        _default_registry.register(ToolSpec(name=name, description=description, parameters=parameters, handler=fn))
        return fn

    return decorator


def default_registry() -> ToolRegistry:
    return _default_registry


def load_builtin_tools() -> ToolRegistry:
    from . import calculator, read_docs, search, todo, weather

    registry = ToolRegistry()
    for module in (calculator, search, weather, todo, read_docs):
        module.register(registry)
    return registry
