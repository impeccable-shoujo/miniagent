"""LLM 客户端：OpenAI 兼容接口（httpx + SSE 流式）、测试脚本桩、离线演示规则桩。"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import httpx

from .config import Config
from .errors import LLMError, ScriptedExhaustedError
from .parser import ToolCall, parse_llm_output
from .session import Message


@dataclass
class LLMResult:
    text: str = ""
    native_tool_calls: list[ToolCall] = field(default_factory=list)
    first_token_ms: int | None = None
    chunks: int = 0
    streamed: bool = False


class LLMClient(Protocol):
    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        on_delta: Callable[[str], None] | None = None,
        purpose: str = "chat",
    ) -> LLMResult: ...


def _to_openai_messages(messages: list[Message]) -> list[dict]:
    """把内部消息转成 OpenAI 兼容格式；只有带原生 tool_calls 的助手消息之后的工具结果才用 tool 角色。"""
    out: list[dict] = []
    native_ids: set[str] = set()
    for msg in messages:
        if msg.role == "assistant":
            entry: dict = {"role": "assistant", "content": msg.content}
            calls = (msg.extra or {}).get("tool_calls") or []
            if calls:
                entry["tool_calls"] = calls
                for call in calls:
                    call_id = call.get("id")
                    if call_id:
                        native_ids.add(str(call_id))
            out.append(entry)
        elif msg.role == "tool":
            if msg.tool_call_id and msg.tool_call_id in native_ids:
                out.append({"role": "tool", "tool_call_id": msg.tool_call_id, "content": msg.content})
            else:
                name = msg.name or "tool"
                out.append({"role": "user", "content": f"[tool_result name={name}]\n{msg.content}\n[/tool_result]"})
        else:
            out.append({"role": msg.role, "content": msg.content})
    return out


def _status_error(status: int, body: str) -> LLMError:
    retryable = status in (408, 409, 429) or status >= 500
    return LLMError(f"LLM 接口返回 {status}: {body[:200]}", retryable=retryable, status=status)


def _parse_tool_calls(raw_calls: list[dict]) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for i, raw in enumerate(raw_calls):
        fn = raw.get("function") or {}
        args_raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
        except json.JSONDecodeError:
            args = {}
        if not isinstance(args, dict):
            args = {}
        calls.append(ToolCall(id=str(raw.get("id") or f"call_{i}"), name=str(fn.get("name", "")), arguments=args))
    return calls


class OpenAICompatClient:
    def __init__(self, cfg: Config, *, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self._transport = transport

    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        on_delta: Callable[[str], None] | None = None,
        purpose: str = "chat",
    ) -> LLMResult:
        use_stream = self.cfg.stream and purpose == "chat"
        payload: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": _to_openai_messages(messages),
            "temperature": self.cfg.temperature,
        }
        if use_stream:
            payload["stream"] = True
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self.cfg.api_key}", "Content-Type": "application/json"}
        try:
            with httpx.Client(timeout=self.cfg.request_timeout, transport=self._transport) as client:
                if use_stream:
                    return self._stream(client, url, headers, payload, on_delta)
                return self._non_stream(client, url, headers, payload)
        except LLMError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMError(f"LLM 请求失败: {exc}", retryable=True) from exc

    def _stream(
        self,
        client: httpx.Client,
        url: str,
        headers: dict,
        payload: dict,
        on_delta: Callable[[str], None] | None,
    ) -> LLMResult:
        start = time.perf_counter()
        parts: list[str] = []
        first_token_ms: int | None = None
        chunks = 0
        tool_acc: dict[int, dict] = {}

        with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = resp.read().decode("utf-8", errors="replace")
                raise _status_error(resp.status_code, body)
            for line in resp.iter_lines():
                line = line.strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    # 单行解析失败不中断整条流
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    if first_token_ms is None:
                        first_token_ms = int((time.perf_counter() - start) * 1000)
                    chunks += 1
                    parts.append(content)
                    if on_delta is not None:
                        on_delta(content)
                for tc in delta.get("tool_calls") or []:
                    if first_token_ms is None:
                        first_token_ms = int((time.perf_counter() - start) * 1000)
                    chunks += 1
                    idx = int(tc.get("index", 0))
                    acc = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        acc["id"] = str(tc["id"])
                    fn = tc.get("function") or {}
                    name_piece = fn.get("name")
                    if name_piece:
                        if not acc["name"]:
                            acc["name"] = name_piece
                        elif not acc["name"].endswith(name_piece):
                            acc["name"] += name_piece
                    if fn.get("arguments"):
                        acc["arguments"] += str(fn["arguments"])

        native_calls: list[ToolCall] = []
        for idx in sorted(tool_acc):
            acc = tool_acc[idx]
            raw_args = acc["arguments"].strip()
            try:
                args = json.loads(raw_args) if raw_args else {}
            except json.JSONDecodeError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            native_calls.append(ToolCall(id=acc["id"] or f"call_{idx}", name=acc["name"], arguments=args))

        return LLMResult(
            text="".join(parts),
            native_tool_calls=native_calls,
            first_token_ms=first_token_ms,
            chunks=chunks,
            streamed=True,
        )

    def _non_stream(self, client: httpx.Client, url: str, headers: dict, payload: dict) -> LLMResult:
        resp = client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise _status_error(resp.status_code, resp.text)
        data = resp.json()
        choices = data.get("choices") or []
        message = (choices[0].get("message") or {}) if choices else {}
        text = message.get("content") or ""
        native_calls = _parse_tool_calls(message.get("tool_calls") or [])
        return LLMResult(text=text, native_tool_calls=native_calls, chunks=1 if text else 0, streamed=False)


class ScriptedLLM:
    """测试用：按脚本顺序返回预设输出，支持流式分块与异常注入。"""

    def __init__(self, script: list[dict], *, chunk_size: int = 16):
        self._script = list(script)
        self._chunk_size = max(1, chunk_size)
        self.calls: list[dict] = []

    def _pop(self, purpose: str) -> dict | None:
        for i, item in enumerate(self._script):
            if item.get("purpose") == purpose:
                return self._script.pop(i)
        if purpose in ("compress", "memory"):
            return None
        for i, item in enumerate(self._script):
            if "purpose" not in item:
                return self._script.pop(i)
        return None

    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        on_delta: Callable[[str], None] | None = None,
        purpose: str = "chat",
    ) -> LLMResult:
        self.calls.append({"purpose": purpose, "messages": list(messages), "tools": tools})
        item = self._pop(purpose)
        if item is None:
            if purpose in ("compress", "memory"):
                return LLMResult()
            raise ScriptedExhaustedError(f"脚本已耗尽（purpose={purpose}）")
        if "error" in item:
            err = item["error"]
            raise LLMError(
                str(err.get("message", "scripted error")),
                retryable=bool(err.get("retryable", False)),
                status=err.get("status"),
            )
        text = item.get("text", "")
        if item.get("native_tool_calls"):
            calls = [
                ToolCall(id=str(tc.get("id", f"call_{i}")), name=str(tc["name"]), arguments=dict(tc.get("arguments", {})))
                for i, tc in enumerate(item["native_tool_calls"])
            ]
            return LLMResult(text=text, native_tool_calls=calls, chunks=1, streamed=False)
        chunks = 0
        for i in range(0, len(text), self._chunk_size):
            piece = text[i : i + self._chunk_size]
            chunks += 1
            if on_delta is not None:
                on_delta(piece)
        return LLMResult(
            text=text,
            chunks=chunks,
            streamed=on_delta is not None,
            first_token_ms=0 if on_delta is not None else None,
        )


class RuleLLM:
    """离线演示用规则桩：不联网、确定性输出，覆盖多窗口、复合工具调用、追问等演示路径。"""

    CITIES = ["广州", "厦门", "北京", "上海", "深圳", "杭州", "成都", "武汉", "西安", "南京"]
    _ARITH_RE = re.compile(r"[0-9(][0-9.\s+\-*/%()]*[0-9)]")
    _FOLLOW_OP_RE = re.compile(r"^(?:那|那么|再|接着)?\s*(乘|加|减|除|\+|-|\*|/)\s*(\d+(?:\.\d+)?)")

    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        on_delta: Callable[[str], None] | None = None,
        purpose: str = "chat",
    ) -> LLMResult:
        if purpose != "chat":
            return LLMResult()
        last = messages[-1]
        if last.role == "tool":
            text = self._after_tool(messages)
        elif last.role == "user":
            text = self._from_user(messages, last.content)
        else:
            text = self._final("好的。")
        chunks = 0
        for i in range(0, len(text), 24):
            piece = text[i : i + 24]
            chunks += 1
            if on_delta is not None:
                on_delta(piece)
        return LLMResult(text=text, chunks=chunks, streamed=on_delta is not None, first_token_ms=0 if on_delta is not None else None)

    def _after_tool(self, messages: list[Message]) -> str:
        last_assistant = max(i for i, m in enumerate(messages) if m.role == "assistant")
        parsed = parse_llm_output(messages[last_assistant].content)
        tool_msgs = [m for m in messages[last_assistant + 1 :] if m.role == "tool"]
        expected = len(parsed.tool_calls)
        if len(tool_msgs) < expected:
            remaining = parsed.tool_calls[len(tool_msgs) :]
            return self._tool_calls("继续执行剩余的工具调用", remaining)
        summary = "；".join(self._describe_tool_message(m) for m in tool_msgs)
        return self._final(summary or "工具已执行完成。")

    def _describe_tool_message(self, msg: Message) -> str:
        try:
            payload = json.loads(msg.content)
        except json.JSONDecodeError:
            return f"{msg.name} 返回了无法解析的结果"
        if not payload.get("ok"):
            return f"{msg.name} 调用失败：{payload.get('error')}"
        data = payload.get("data") or {}
        name = msg.name
        if name == "weather":
            return (
                f"{data.get('city')}今天{data.get('condition')}，气温 {data.get('temp_low')}~{data.get('temp_high')}℃，"
                f"湿度 {data.get('humidity')}%，{data.get('tip')}"
            )
        if name == "todo":
            changed = data.get("changed")
            todos = data.get("todos") or []
            listing = self._format_todos(todos)
            if changed and changed.get("action") == "add":
                return f"已记录待办「{changed.get('content')}」，当前待办：{listing}"
            if changed and changed.get("action") == "done":
                return f"已把待办 {changed.get('todo_id')} 标记为完成，当前待办：{listing}"
            if changed and changed.get("action") == "remove":
                return f"已删除待办 {changed.get('todo_id')}，当前待办：{listing}"
            return f"当前待办：{listing}"
        if name == "calculator":
            return f"{data.get('expression')} 的计算结果是 {data.get('result')}"
        if name == "search":
            results = data.get("results") or []
            if not results:
                return "没有搜索到相关内容"
            return "搜索到：" + "；".join(f"{r.get('title')}（{r.get('snippet')}）" for r in results[:3])
        if name == "read_docs":
            if "docs" in data:
                return "可用文档：" + "、".join(data.get("docs") or [])
            content = str(data.get("content", "")).replace("\n", " ")
            return f"文档 {data.get('doc_name')} 的内容摘要：{content[:120]}"
        return json.dumps(data, ensure_ascii=False)[:120]

    @staticmethod
    def _format_todos(todos: list[dict]) -> str:
        if not todos:
            return "暂无待办"
        return "；".join(f"{t.get('id')}. {t.get('content')}{'（已完成）' if t.get('done') else ''}" for t in todos)

    def _from_user(self, messages: list[Message], text: str) -> str:
        stripped = text.strip()
        if stripped.startswith("[format_error]"):
            return self._final("抱歉，我重新整理一下：请告诉我需要我做什么。")
        if stripped.startswith("[system_note]"):
            return self._final("已达到最大工具调用步数，我先直接回答：请告诉我你希望继续了解哪一部分。")

        memory_answer = self._answer_from_memory(messages, stripped)
        if memory_answer is not None:
            return memory_answer

        if "待办" in stripped and any(k in stripped for k in ("刚才", "之前", "上一个")):
            todo_answer = self._last_todo_answer(messages)
            if todo_answer is not None:
                return todo_answer

        follow = self._FOLLOW_OP_RE.match(stripped)
        if follow:
            last_number = self._last_calculator_result(messages)
            if last_number is not None:
                op = {"乘": "*", "加": "+", "减": "-", "除": "/"}.get(follow.group(1), follow.group(1))
                expression = f"{last_number} {op} {follow.group(2)}"
                return self._tool_calls("在上一次计算结果的基础上继续计算", [ToolCall("call_0", "calculator", {"expression": expression})])

        if "天气" in stripped and "待办" in stripped and any(k in stripped for k in ("记", "加")):
            city = self._extract_city(stripped)
            content = self._extract_todo_content(stripped)
            calls = [
                ToolCall("call_0", "weather", {"city": city}),
                ToolCall("call_1", "todo", {"action": "add", "content": content}),
            ]
            return self._tool_calls("先查天气，再记录待办", calls)

        if "天气" in stripped:
            city = self._extract_city(stripped)
            return self._tool_calls("查询天气", [ToolCall("call_0", "weather", {"city": city})])

        expr = self._extract_expression(stripped)
        if expr:
            return self._tool_calls("计算表达式", [ToolCall("call_0", "calculator", {"expression": expr})])

        if "待办" in stripped:
            if any(k in stripped for k in ("记", "加", "添加", "新增")):
                content = self._extract_todo_content(stripped)
                return self._tool_calls("记录待办", [ToolCall("call_0", "todo", {"action": "add", "content": content})])
            return self._tool_calls("查看待办", [ToolCall("call_0", "todo", {"action": "list"})])

        if any(k in stripped for k in ("搜索", "搜一下", "查一下", "查查")):
            query = re.sub(r"^(帮我)?(搜索|搜一下|查一下|查查)[一下]?\s*", "", stripped).strip("：:，,。 ") or stripped
            return self._tool_calls("搜索资料", [ToolCall("call_0", "search", {"query": query[:100]})])

        if "文档" in stripped:
            doc_name = self._pick_doc(stripped)
            return self._tool_calls("读取知识库文档", [ToolCall("call_0", "read_docs", {"doc_name": doc_name})])

        return self._final(f"好的，我收到了：{stripped}")

    def _answer_from_memory(self, messages: list[Message], text: str) -> str | None:
        if not any(k in text for k in ("我是谁", "记得我", "我叫什么")):
            return None
        system_text = messages[0].content if messages and messages[0].role == "system" else ""
        marker = "## 相关长期记忆"
        idx = system_text.find(marker)
        if idx == -1:
            return self._final("我还不了解你的个人信息，你可以告诉我，我会记住。")
        rest = system_text[idx + len(marker) :]
        cut = rest.find("\n## ")
        if cut != -1:
            rest = rest[:cut]
        facts = [line.strip("- ").strip() for line in rest.splitlines() if line.strip().startswith("- ")]
        if not facts:
            return self._final("我还不了解你的个人信息，你可以告诉我，我会记住。")
        return self._final("根据我的长期记忆：" + "；".join(facts))

    def _last_todo_answer(self, messages: list[Message]) -> str | None:
        for msg in reversed(messages):
            if msg.role == "tool" and msg.name == "todo":
                try:
                    payload = json.loads(msg.content)
                    todos = (payload.get("data") or {}).get("todos") or []
                except json.JSONDecodeError:
                    return None
                return self._final(f"刚才记录的待办是：{self._format_todos(todos)}")
        return None

    @staticmethod
    def _last_calculator_result(messages: list[Message]) -> str | None:
        for msg in reversed(messages):
            if msg.role == "tool" and msg.name == "calculator":
                try:
                    payload = json.loads(msg.content)
                    result = (payload.get("data") or {}).get("result")
                except json.JSONDecodeError:
                    return None
                if result is not None:
                    return str(result)
        return None

    def _extract_city(self, text: str) -> str:
        for city in self.CITIES:
            if city in text:
                return city
        return "广州"

    @staticmethod
    def _extract_todo_content(text: str) -> str:
        for sep in ("：", ":"):
            if sep in text:
                candidate = text.rsplit(sep, 1)[-1].strip("。！! ")
                if candidate:
                    return candidate[:200]
        after = re.split(r"待办", text, maxsplit=1)[-1]
        after = re.sub(r"^[，,。\s]*(记一下|记个|记下|记录|添加|加个|加一下)?[，,。\s]*", "", after).strip("。！! ")
        return (after or "未命名待办")[:200]

    @staticmethod
    def _extract_expression(text: str) -> str | None:
        for match in RuleLLM._ARITH_RE.finditer(text):
            candidate = match.group(0).strip()
            if not re.search(r"\d", candidate):
                continue
            if not re.search(r"[+\-*/%]", candidate):
                continue
            # 去掉末尾悬空的运算符，避免把“1+1 等于几”里的尾随符号带进去
            candidate = candidate.rstrip("+-*/% ")
            if re.search(r"\d", candidate):
                return candidate
        return None

    @staticmethod
    def _pick_doc(text: str) -> str:
        lowered = text.lower()
        if "miniagent" in lowered or "介绍" in text:
            return "miniagent_intro.md"
        if "设计" in text:
            return "agent_design_notes.md"
        if "面试" in text or "faq" in lowered:
            return "interview_faq.md"
        return ""

    @staticmethod
    def _tool_calls(thought: str, calls: list[ToolCall]) -> str:
        blocks = [
            f'<tool_call>{{"name": "{call.name}", "arguments": {json.dumps(call.arguments, ensure_ascii=False)}}}</tool_call>'
            for call in calls
        ]
        return f"<thought>{thought}</thought>\n" + "\n".join(blocks)

    @staticmethod
    def _final(text: str) -> str:
        return f"<thought>整理回答</thought>\n<final>{text}</final>"
