"""上下文组装、token 估算、压缩与截断。"""

from __future__ import annotations

import time
from typing import Any

from .config import Config
from .session import Message, Session
from .textutil import estimate_tokens, tokenize  # noqa: F401  tokenize 供外部从 context 引用
from .trace import Tracer

SYSTEM_PROMPT_TEMPLATE = """你是 MiniAgent，一个简洁、可靠的中文 AI 助手。当前日期：{date}。

## 工具
{tool_section}

## 输出协议（必须严格遵守）
每次回复只能是以下两种形式之一，不要输出协议之外的多余文字：
1. 需要调用工具时：
<thought>你的简短思考过程</thought>
<tool_call>{"name": "工具名", "arguments": {参数对象}}</tool_call>
（同一轮可连续输出多个 <tool_call> 块）
2. 直接回答或已获得足够信息时：
<thought>你的简短思考过程</thought>
<final>给用户的最终回答</final>

## 行为约束
- 需要计算、查天气、搜索、读写待办、读文档时必须调用工具，不要编造工具结果。
- 工具返回 ok=false 时，根据 error 和 hint 修正参数或向用户说明原因。
- 最终回答简洁、直接，使用中文。
"""

NATIVE_TOOL_SECTION = "可使用请求中提供的工具（function calling）；不需要工具时直接回答。"

COMPRESS_PROMPT = """你是一个对话摘要器。请把给定的早期对话压缩成一段简洁的中文摘要，供后续对话继续使用。
要求：
- 保留用户目标与偏好、已确认的事实与结论、待办或未完成事项、重要工具结果中的关键数值；
- 丢弃寒暄、重复内容和无关细节；
- 300 字以内，只输出摘要正文，不要任何前缀或解释。"""


def build_system_prompt(cfg: Config, registry: Any, memory_items: list, summary: str, *, native: bool = False) -> str:
    date = time.strftime("%Y-%m-%d")
    tool_section = NATIVE_TOOL_SECTION if native else registry.render_for_prompt()
    text = SYSTEM_PROMPT_TEMPLATE.replace("{date}", date).replace("{tool_section}", tool_section)
    if memory_items:
        text += "\n\n## 相关长期记忆\n" + "\n".join(f"- {item.text}" for item in memory_items)
    if summary:
        text += "\n\n## 本会话摘要（早期对话的压缩结果）\n" + summary
    return text


def build_messages(
    session: Session,
    memory_items: list,
    cfg: Config,
    registry: Any,
    *,
    native: bool = False,
    extra: list[Message] | None = None,
) -> list[Message]:
    system_text = build_system_prompt(cfg, registry, memory_items, session.summary, native=native)
    history = list(session.messages[session.summarized_until :])
    if extra:
        history.extend(extra)
    return [Message(role="system", content=system_text)] + history


def _turn_boundaries(messages: list[Message], start: int) -> list[int]:
    boundaries = []
    for i in range(start, len(messages)):
        msg = messages[i]
        if msg.role == "user" and not msg.content.startswith("[format_error]"):
            boundaries.append(i)
    return boundaries


def _history_tokens(session: Session) -> int:
    return sum(estimate_tokens(m.content) for m in session.messages[session.summarized_until :])


def _total_tokens(session: Session, base_tokens: int) -> int:
    return base_tokens + estimate_tokens(session.summary) + _history_tokens(session)


def _extractive_summary(chunk: list[Message]) -> str:
    parts = []
    for msg in chunk:
        stripped = msg.content.strip()
        first_line = stripped.splitlines()[0] if stripped else ""
        if first_line:
            parts.append(f"{msg.role}: {first_line[:120]}")
    return f"…（共 {len(chunk)} 条早期消息）" + "；".join(parts)


def _summarize(old_summary: str, chunk: list[Message], llm: Any) -> tuple[str, str]:
    transcript = "\n".join(f"{m.role}: {m.content[:400]}" for m in chunk)
    prompt = [
        Message(role="system", content=COMPRESS_PROMPT),
        Message(role="user", content=f"已有摘要：{old_summary or '无'}\n\n需要压缩的对话：\n{transcript}"),
    ]
    try:
        result = llm.complete(prompt, purpose="compress")
        text = (result.text or "").strip()
        if text:
            return text, "llm"
    except Exception:
        # 摘要调用失败时降级为抽取式摘要，不影响主流程
        pass
    return _extractive_summary(chunk), "extractive"


def _compress_to(session: Session, cut: int, cfg: Config, llm: Any, tracer: Tracer, base_tokens: int) -> bool:
    start = session.summarized_until
    chunk = session.messages[start:cut]
    if not chunk:
        return False
    before = _total_tokens(session, base_tokens)
    new_summary, method = _summarize(session.summary, chunk, llm)
    session.summary = new_summary
    session.summarized_until = cut
    after = _total_tokens(session, base_tokens)
    tracer.emit(
        "compression",
        before_tokens=before,
        after_tokens=after,
        summarized_count=len(chunk),
        method=method,
    )
    return True


_TRUNCATE_MARKER = "…[已截断]"
_OMITTED_ASSISTANT = "<thought>较早的工具调用已省略</thought>"
_OMITTED_RESULT = '{"ok": true, "omitted": true}'


def _truncate_to_tokens(text: str, target_tokens: int) -> str:
    """二分出最长前缀，使截断后的估算 token 不超过目标值，一次截到位。"""
    if estimate_tokens(text) <= target_tokens:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if estimate_tokens(text[:mid] + _TRUNCATE_MARKER) <= target_tokens:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + _TRUNCATE_MARKER


def _is_tool_call_message(msg: Message) -> bool:
    return msg.role == "assistant" and ("<tool_call>" in msg.content or bool((msg.extra or {}).get("tool_calls")))


def _tool_call_groups(messages: list[Message], start: int) -> list[tuple[int, int]]:
    """按「assistant 工具调用 + 随后的 tool 结果」分组，返回 [start, end) 区间。"""
    groups: list[tuple[int, int]] = []
    i = start
    while i < len(messages):
        if _is_tool_call_message(messages[i]):
            j = i + 1
            while j < len(messages) and messages[j].role == "tool":
                j += 1
            groups.append((i, j))
            i = j
        else:
            i += 1
    return groups


def hard_truncate(session: Session, cfg: Config, base_tokens: int = 0, tracer: Tracer | None = None) -> bool:
    """压缩后仍超预算时的兜底：折叠旧工具组 → 一次性截断超长消息 → 丢弃最旧 Turn。"""
    budget = cfg.context_budget
    before = _total_tokens(session, base_tokens)
    changed = False

    # 单 Turn 内没有旧 Turn 边界可推进，先把更早的工具调用组折叠成占位，保留最近一组
    groups = _tool_call_groups(session.messages, session.summarized_until)
    for start, end in groups[:-1]:
        if _total_tokens(session, base_tokens) <= budget:
            break
        assistant = session.messages[start]
        if assistant.content == _OMITTED_ASSISTANT:
            continue
        assistant.content = _OMITTED_ASSISTANT
        for msg in session.messages[start + 1 : end]:
            msg.content = _OMITTED_RESULT
        changed = True

    while _total_tokens(session, base_tokens) > budget:
        active = session.messages[session.summarized_until :]
        longest = max(active, key=lambda m: estimate_tokens(m.content), default=None)
        if longest is None or estimate_tokens(longest.content) <= budget * 0.5:
            break
        truncated = _truncate_to_tokens(longest.content, max(1, int(budget * 0.3)))
        if truncated == longest.content:
            break
        longest.content = truncated
        changed = True

    while _total_tokens(session, base_tokens) > budget:
        next_boundaries = [b for b in _turn_boundaries(session.messages, session.summarized_until) if b > session.summarized_until]
        if not next_boundaries:
            break
        session.summarized_until = next_boundaries[0]
        changed = True

    if changed and tracer is not None:
        tracer.emit(
            "compression",
            before_tokens=before,
            after_tokens=_total_tokens(session, base_tokens),
            summarized_count=0,
            method="hard_truncate",
        )
    return changed


def maybe_compress(session: Session, cfg: Config, llm: Any, tracer: Tracer, base_tokens: int = 0) -> bool:
    budget = cfg.context_budget
    if _total_tokens(session, base_tokens) <= budget * 0.8:
        return False

    messages = session.messages
    start = session.summarized_until
    boundaries = [b for b in _turn_boundaries(messages, start) if b > start and len(messages) - b >= 4]
    target = budget * 0.5
    cut = None
    for boundary in boundaries:
        remaining = base_tokens + estimate_tokens(session.summary) + sum(estimate_tokens(m.content) for m in messages[boundary:])
        if remaining <= target:
            cut = boundary
            break
    if cut is None and boundaries:
        cut = boundaries[-1]

    compressed = False
    if cut is not None:
        compressed = _compress_to(session, cut, cfg, llm, tracer, base_tokens)
    if _total_tokens(session, base_tokens) > budget:
        hard_truncate(session, cfg, base_tokens, tracer)
    return compressed


def compact_now(
    session: Session,
    cfg: Config,
    llm: Any,
    tracer: Tracer,
    base_tokens: int = 0,
    keep_recent: int = 4,
) -> bool:
    """手动 /compact：尽量把除最近 keep_recent 条以外的旧 Turn 压缩成摘要。"""
    start = session.summarized_until
    boundaries = [b for b in _turn_boundaries(session.messages, start) if b > start and len(session.messages) - b >= keep_recent]
    if not boundaries:
        return False
    return _compress_to(session, boundaries[-1], cfg, llm, tracer, base_tokens)
