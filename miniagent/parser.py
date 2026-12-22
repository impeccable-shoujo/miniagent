"""LLM 输出解析器：提取思考过程、工具调用、最终答案，并容忍常见格式偏差。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    thought: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    final: str | None = None
    raw: str = ""
    parse_error: str | None = None
    used_fallback: bool = False


_THOUGHT_RE = re.compile(r"<thought>(.*?)</thought>", re.IGNORECASE | re.DOTALL)
_TOOL_CALL_RE = re.compile(r"<tool_call>(.*?)</tool_call>", re.IGNORECASE | re.DOTALL)
_FINAL_RE = re.compile(r"<final>(.*?)</final>", re.IGNORECASE | re.DOTALL)
_FENCE_HEAD_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*")
_FENCE_TAIL_RE = re.compile(r"\s*```$")


def strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    cleaned = _FENCE_HEAD_RE.sub("", cleaned)
    cleaned = _FENCE_TAIL_RE.sub("", cleaned)
    return cleaned.strip()


def _loads_tolerant(candidate: str):
    """先直接解析，失败再剥离模型多写的双层花括号或截取首尾大括号，仍失败返回 (None, 错误信息)。"""
    attempts = [candidate]
    stripped = candidate.strip()
    # 部分模型会照抄模板把 JSON 写成 {{...}}，剥掉多余的一层再试
    if stripped.startswith("{{") and stripped.endswith("}}"):
        attempts.append(stripped[1:-1])
    last_error = ""
    for text in attempts:
        try:
            return json.loads(text), ""
        except json.JSONDecodeError as exc:
            last_error = str(exc)
    start, end = candidate.find("{"), candidate.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(candidate[start : end + 1]), ""
        except json.JSONDecodeError as exc:
            last_error = str(exc)
    return None, last_error


def _parse_tool_call_block(block: str, index: int) -> ToolCall:
    cleaned = strip_code_fence(block)
    normalized = cleaned.replace("｛", "{").replace("｝", "}").replace("“", '"').replace("”", '"')
    data, last_error = _loads_tolerant(cleaned)
    if data is None and normalized != cleaned:
        data, last_error = _loads_tolerant(normalized)
    if data is None:
        raise ValueError(last_error or "无法解析为 JSON")
    if not isinstance(data, dict):
        raise ValueError("工具调用必须是 JSON 对象")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("缺少工具名 name")
    arguments = data.get("arguments", data.get("args", data.get("parameters", {})))
    if arguments is None:
        arguments = {}
    if isinstance(arguments, str):
        if not arguments.strip():
            arguments = {}
        else:
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                raise ValueError("arguments 不是合法 JSON")
    if not isinstance(arguments, dict):
        raise ValueError("arguments 必须是对象")
    return ToolCall(id=f"call_{index}", name=name.strip(), arguments=arguments)


def parse_llm_output(text: str) -> LLMResponse:
    raw = text or ""
    if not raw.strip():
        return LLMResponse(raw=raw, parse_error="模型输出为空")

    work = raw.replace("\ufeff", "")
    thought_match = _THOUGHT_RE.search(work)
    thought = thought_match.group(1).strip() if thought_match else ""

    tool_calls: list[ToolCall] = []
    errors: list[str] = []
    for block in _TOOL_CALL_RE.findall(work):
        try:
            tool_calls.append(_parse_tool_call_block(block, len(tool_calls)))
        except ValueError as exc:
            errors.append(f"工具调用 JSON 解析失败: {exc}")

    final_match = _FINAL_RE.search(work)
    final = final_match.group(1).strip() if final_match else ""

    if tool_calls:
        return LLMResponse(thought=thought, tool_calls=tool_calls, raw=raw)
    if final:
        return LLMResponse(thought=thought, final=final, raw=raw)
    if errors:
        return LLMResponse(thought=thought, raw=raw, parse_error="; ".join(errors))

    plain_source = _THOUGHT_RE.sub("", work).strip()
    if not plain_source:
        if thought:
            return LLMResponse(thought=thought, final=thought, raw=raw, used_fallback=True)
        return LLMResponse(raw=raw, parse_error="模型输出为空")

    stripped = strip_code_fence(plain_source)
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("name"), str) and data["name"].strip():
        try:
            call = _parse_tool_call_block(stripped, 0)
        except ValueError:
            call = None
        if call is not None:
            return LLMResponse(thought=thought, tool_calls=[call], raw=raw, used_fallback=True)

    return LLMResponse(thought=thought, final=stripped or plain_source, raw=raw, used_fallback=True)


def parse_native(text: str, tool_calls: list[ToolCall]) -> LLMResponse:
    raw = text or ""
    if tool_calls:
        return LLMResponse(thought=raw.strip(), tool_calls=list(tool_calls), raw=raw)
    final = raw.strip()
    if not final:
        return LLMResponse(raw=raw, parse_error="模型输出为空")
    return LLMResponse(final=final, raw=raw)
