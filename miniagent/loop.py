"""Agent 主循环：Turn 状态机、解析修复、重试、收尾与工具调度。"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from .config import Config
from .context import build_messages, build_system_prompt, compact_now, estimate_tokens, maybe_compress
from .errors import LLMError, LLMUnavailableError
from .memory import MemoryStore, extract_memories
from .parser import LLMResponse, parse_llm_output, parse_native
from .session import Message, Session, SessionStore
from .trace import Tracer
from .tools import ToolContext, ToolRegistry


@dataclass
class TurnResult:
    final_text: str
    steps: int
    truncated: bool = False
    stopped_reason: str = "final"
    error: str | None = None


class AgentLoop:
    def __init__(
        self,
        cfg: Config,
        llm: Any,
        registry: ToolRegistry,
        store: SessionStore,
        memory_store: MemoryStore,
        console: Any = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.cfg = cfg
        self.llm = llm
        self.registry = registry
        self.store = store
        self.memory_store = memory_store
        self.console = console
        self.sleep_fn = sleep_fn

    def _system_base(self, native: bool) -> str:
        return build_system_prompt(self.cfg, self.registry, [], "", native=native)

    def _tool_ctx(self, session: Session) -> ToolContext:
        return ToolContext(session_id=session.session_id, todo_state=session.todo_state, data_dir=self.cfg.data_dir)

    def run_turn(self, session: Session, user_input: str, on_delta: Callable[[str], None] | None = None) -> TurnResult:
        turn_id = "t_" + uuid.uuid4().hex[:4]
        tracer = Tracer(self.cfg.data_dir, session.session_id)
        tracer.set_context(turn_id=turn_id, step=0)

        # 失败回合要能整体回滚到本轮开始前，避免半截历史留在会话里
        start_len = len(session.messages)
        start_turn_count = session.turn_count
        start_title = session.title
        session.turn_count += 1
        session.messages.append(Message(role="user", content=user_input))
        if session.title.startswith("新会话 ") and session.turn_count == 1:
            session.title = user_input.strip()[:20] or session.title
        self.store.save(session)

        memory_items: list = []
        if self.cfg.memory_enabled:
            outcome = self.memory_store.recall_details(user_input, self.cfg.memory_top_k)
            memory_items = outcome.items
            tracer.emit(
                "memory_recall",
                query=user_input,
                hit_ids=[item.id for item in memory_items],
                recall_fallback=outcome.fallback,
                method=outcome.method,
            )

        native = self.cfg.mode != "text"
        base_tokens = estimate_tokens(self._system_base(native))
        if maybe_compress(session, self.cfg, self.llm, tracer, base_tokens=base_tokens):
            self.store.save(session)

        # 解析修复消息只参与当轮请求，不写入持久历史；总调用数把强制收尾那次也计入
        ephemeral: list[Message] = []
        max_calls = self.cfg.max_steps + 3
        calls = 0
        repairs = 0

        for step in range(1, self.cfg.max_steps + 1):
            tracer.set_context(step=step)
            messages = build_messages(session, memory_items, self.cfg, self.registry, native=native)
            response: LLMResponse | None = None
            result = None
            if self.cfg.verbose and self.console is not None:
                self.console.info(f"[step {step}] 调用模型，消息 {len(messages)} 条")

            while True:
                if calls >= max_calls:
                    break
                calls += 1
                try:
                    result = self._call_llm(
                        messages,
                        tools=self.registry.schemas() if native else None,
                        on_delta=on_delta,
                        tracer=tracer,
                        step=step,
                    )
                except LLMUnavailableError as exc:
                    tracer.emit("turn_end", stopped_reason="llm_error", steps=step, truncated=False, final_preview="")
                    self._rollback_turn(session, start_len, start_turn_count, start_title)
                    self.store.save(session)
                    return TurnResult(
                        final_text=f"调用模型失败：{exc}。请稍后重试。",
                        steps=step,
                        stopped_reason="llm_error",
                        error=str(exc),
                    )

                if native and result.native_tool_calls:
                    response = parse_native(result.text, result.native_tool_calls)
                else:
                    response = parse_llm_output(result.text)
                if response.used_fallback:
                    tracer.emit("parse_fallback", reason="no_protocol_tags")

                if response.parse_error:
                    tracer.emit("parse_error", error=response.parse_error, raw_preview=(result.text or "")[:200])
                    if repairs < 2 and calls < max_calls:
                        repairs += 1
                        ephemeral.append(Message(role="assistant", content=result.text or "(空输出)"))
                        ephemeral.append(
                            Message(
                                role="user",
                                content=(
                                    f"[format_error] 你的上一条输出不符合格式要求：{response.parse_error}。"
                                    "请严格按系统提示的格式重新输出。"
                                ),
                            )
                        )
                        messages = build_messages(
                            session, memory_items, self.cfg, self.registry, native=native, extra=ephemeral
                        )
                        continue
                    response = LLMResponse(final="（模型输出格式异常，未能完成解析。）", raw=result.text or "")
                    result = None
                break

            ephemeral.clear()
            if response is None:
                break

            if response.tool_calls:
                extra = None
                if native and result is not None and result.native_tool_calls:
                    extra = {
                        "tool_calls": [
                            {
                                "id": call.id,
                                "type": "function",
                                "function": {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)},
                            }
                            for call in response.tool_calls
                        ]
                    }
                session.messages.append(Message(role="assistant", content=(result.text if result else "") or "", extra=extra))
                for call in response.tool_calls:
                    tracer.emit("tool_call", name=call.name, arguments=call.arguments)
                    if self.console is not None:
                        self.console.tool_call(call.name, call.arguments)
                    tool_result = self.registry.execute(call.name, call.arguments, self._tool_ctx(session))
                    if tool_result.ok:
                        tracer.emit(
                            "tool_result",
                            name=call.name,
                            ok=True,
                            duration_ms=tool_result.duration_ms,
                            preview=tool_result.text[:200],
                        )
                        if self.console is not None:
                            self.console.tool_result(call.name, tool_result)
                    else:
                        tracer.emit("tool_error", name=call.name, error=tool_result.error)
                        if self.console is not None:
                            self.console.tool_error(call.name, tool_result)
                    session.messages.append(
                        Message(role="tool", name=call.name, content=tool_result.text, tool_call_id=call.id)
                    )
                self.store.save(session)
                continue

            final_text = response.final or ""
            stored = result.text if (result is not None and result.text.strip()) else f"<final>{final_text}</final>"
            session.messages.append(Message(role="assistant", content=stored))
            self.store.save(session)
            extract_memories(self.llm, self.memory_store, session.session_id, user_input, final_text, self.cfg, tracer)
            tracer.emit("turn_end", stopped_reason="final", steps=step, truncated=False, final_preview=final_text[:200])
            self.store.save(session)
            return TurnResult(final_text=final_text, steps=step, stopped_reason="final")

        tracer.set_context(step=self.cfg.max_steps + 1)
        messages = build_messages(session, memory_items, self.cfg, self.registry, native=native)
        messages.append(
            Message(
                role="user",
                content=(
                    f"[system_note] 已达到最大工具调用步数（{self.cfg.max_steps}），"
                    "请不要再调用任何工具，直接基于已有信息给出 <final> 回答。"
                ),
            )
        )
        final_text = ""
        if calls < max_calls:
            calls += 1
            try:
                result = self._call_llm(messages, tools=None, on_delta=on_delta, tracer=tracer, step=self.cfg.max_steps + 1)
                if native and result.native_tool_calls:
                    response = parse_native(result.text, result.native_tool_calls)
                else:
                    response = parse_llm_output(result.text)
                final_text = response.final or ""
            except LLMUnavailableError:
                final_text = ""
        if not final_text:
            final_text = f"已达到最大轮次限制（{self.cfg.max_steps} 步），已停止继续调用工具。"
        session.messages.append(Message(role="assistant", content=f"<final>{final_text}</final>"))
        self.store.save(session)
        tracer.emit(
            "turn_end",
            stopped_reason="max_steps",
            steps=self.cfg.max_steps,
            truncated=True,
            final_preview=final_text[:200],
        )
        return TurnResult(
            final_text=final_text,
            steps=self.cfg.max_steps,
            truncated=True,
            stopped_reason="max_steps",
        )

    @staticmethod
    def _rollback_turn(session: Session, start_len: int, start_turn_count: int, start_title: str) -> None:
        del session.messages[start_len:]
        session.turn_count = start_turn_count
        session.title = start_title

    def _call_llm(
        self,
        messages: list[Message],
        *,
        tools: list[dict] | None,
        on_delta: Callable[[str], None] | None,
        tracer: Tracer,
        step: int,
    ):
        attempts = 3
        backoffs = [0.5, 1.0, 2.0]
        for attempt in range(1, attempts + 1):
            tracer.emit(
                "llm_request",
                messages_count=len(messages),
                tokens_est=sum(estimate_tokens(m.content) for m in messages),
                mode=self.cfg.mode,
                stream=self.cfg.stream,
                purpose="chat",
            )
            start = time.perf_counter()
            try:
                result = self.llm.complete(messages, tools=tools, on_delta=on_delta, purpose="chat")
            except LLMError as exc:
                if not exc.retryable or attempt == attempts:
                    raise LLMUnavailableError(str(exc)) from exc
                backoff = backoffs[min(attempt - 1, len(backoffs) - 1)]
                tracer.emit("retry", attempt=attempt, reason=str(exc), backoff_s=backoff)
                if self.cfg.verbose and self.console is not None:
                    self.console.info(f"[retry] 第 {attempt} 次调用失败：{exc}，{backoff}s 后重试")
                self.sleep_fn(backoff)
                continue
            latency = int((time.perf_counter() - start) * 1000)
            tracer.emit(
                "llm_response",
                latency_ms=latency,
                first_token_ms=result.first_token_ms,
                chunks=result.chunks,
                text_preview=(result.text or "")[:200],
            )
            return result
        raise LLMUnavailableError("LLM 调用失败")

    def force_compact(self, session: Session) -> bool:
        tracer = Tracer(self.cfg.data_dir, session.session_id)
        tracer.set_context(turn_id="manual", step=0)
        native = self.cfg.mode != "text"
        base_tokens = estimate_tokens(self._system_base(native))
        changed = compact_now(session, self.cfg, self.llm, tracer, base_tokens=base_tokens)
        if changed:
            self.store.save(session)
        return changed
