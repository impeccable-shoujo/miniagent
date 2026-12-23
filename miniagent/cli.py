"""CLI：REPL、斜杠命令、Console 渲染与流式标签状态机。"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from .config import Config
from .errors import MiniAgentError
from .llm import OpenAICompatClient, RuleLLM
from .loop import AgentLoop, TurnResult
from .memory import MemoryStore
from .session import Session, SessionMeta, SessionStore
from .tools import load_builtin_tools
from .trace import read_trace

HELP_TEXT = """可用命令：
  /new [标题]      新建会话并切换
  /sessions        列出全部会话
  /switch <id>     切换会话
  /rename <标题>   重命名当前会话
  /history [n]     查看当前会话最近 n 条消息
  /memory          查看长期记忆与当前会话摘要
  /trace [n]       查看当前会话最近 n 条 trace
  /compact         手动压缩上下文
  /help            显示帮助
  /exit            保存并退出"""


class Console:
    def __init__(self, stream=None, color: bool | None = None):
        self.stream = stream or sys.stdout
        self.color = self.stream.isatty() if color is None else color
        self._active_style: str | None = None

    def _write(self, text: str, code: str | None = None, prefix: str = "") -> None:
        self.reset_style()
        if self.color and code:
            self.stream.write(f"\033[{code}m{text}\033[0m\n")
        else:
            self.stream.write(f"{prefix}{text}\n")
        self.stream.flush()

    def reset_style(self) -> None:
        if self._active_style is not None:
            self.stream.write("\033[0m")
            self._active_style = None

    def info(self, text: str) -> None:
        self._write(text, code="36", prefix="[info] ")

    def answer(self, text: str) -> None:
        self._write(text, code=None, prefix="[answer] ")

    def error(self, text: str) -> None:
        self._write(text, code="31", prefix="[error] ")

    def tool_call(self, name: str, arguments: dict) -> None:
        line = f"[tool] {name}({json.dumps(arguments, ensure_ascii=False)})"
        self._write(line, code="36", prefix="")

    def tool_result(self, name: str, result: Any) -> None:
        line = f"[result] {name}: {result.text[:300]}"
        self._write(line, code="2", prefix="")

    def tool_error(self, name: str, result: Any) -> None:
        hint = f"（{result.hint}）" if result.hint else ""
        line = f"[error] {name}: {result.error}{hint}"
        self._write(line, code="31", prefix="")

    def write_raw(self, text: str, style: str = "normal") -> None:
        if not text:
            return
        if self.color:
            if style != self._active_style:
                self.reset_style()
                code = "2" if style == "thought" else "36" if style == "tool" else None
                if code:
                    self.stream.write(f"\033[{code}m")
                    self._active_style = style
        self.stream.write(text)
        self.stream.flush()


_START_TAGS = (("<thought>", "thought"), ("<tool_call>", "tool_call"), ("<final>", "final"))


class StreamPrinter:
    """标签感知的流式渲染器：思考暗色实时输出，最终答案实时输出，工具调用块缓冲后交给主循环打印。"""

    def __init__(self, console: Console):
        self.console = console
        self.buf = ""
        self.state = "outside"
        self.printed_answer = False

    def on_delta(self, chunk: str) -> None:
        self.buf += chunk
        self._drain()

    def finish(self) -> None:
        self._drain()
        if self.buf:
            self._emit(self.buf, self.state)
            self.buf = ""
        self.console.reset_style()
        if self.printed_answer:
            self.console.stream.write("\n")
        self.console.stream.flush()

    def _drain(self) -> None:
        while self.buf:
            if self.state == "outside":
                lowered = self.buf.lower()
                found: tuple[int, str, str] | None = None
                for tag, state in _START_TAGS:
                    idx = lowered.find(tag)
                    if idx != -1 and (found is None or idx < found[0]):
                        found = (idx, tag, state)
                if found is not None:
                    idx, tag, state = found
                    if idx > 0:
                        self._emit(self.buf[:idx], "outside")
                    self.buf = self.buf[idx + len(tag) :]
                    self.state = state
                    continue
                hold = self._partial_suffix(self.buf, [tag for tag, _ in _START_TAGS])
                safe = len(self.buf) - hold
                if safe > 0:
                    self._emit(self.buf[:safe], "outside")
                    self.buf = self.buf[safe:]
                break

            if self.state in ("thought", "final"):
                end_tag = f"</{self.state}>"
                idx = self.buf.lower().find(end_tag)
                if idx != -1:
                    if idx > 0:
                        self._emit(self.buf[:idx], self.state)
                    self.buf = self.buf[idx + len(end_tag) :]
                    self.state = "outside"
                    continue
                hold = self._partial_suffix(self.buf, [end_tag])
                safe = len(self.buf) - hold
                if safe > 0:
                    self._emit(self.buf[:safe], self.state)
                    self.buf = self.buf[safe:]
                break

            idx = self.buf.lower().find("</tool_call>")
            if idx != -1:
                self.buf = self.buf[idx + len("</tool_call>") :]
                self.state = "outside"
                continue
            break

    @staticmethod
    def _partial_suffix(buf: str, tags: list[str]) -> int:
        lowered = buf.lower()
        max_len = min(max((len(tag) for tag in tags), default=1) - 1, len(lowered))
        for k in range(max_len, 0, -1):
            suffix = lowered[-k:]
            if any(tag.startswith(suffix) for tag in tags):
                return k
        return 0

    def _emit(self, text: str, kind: str) -> None:
        if not text:
            return
        if kind == "thought":
            self.console.write_raw(text, "thought")
        elif kind == "final":
            self.printed_answer = True
            self.console.write_raw(text, "normal")
        else:
            if text.strip():
                self.printed_answer = True
            self.console.write_raw(text, "normal")


def build_llm(cfg: Config) -> Any:
    if cfg.llm_provider == "mock":
        return RuleLLM()
    return OpenAICompatClient(cfg)


def run_one_turn(loop: AgentLoop, session: Session, text: str, cfg: Config, console: Console) -> TurnResult:
    printer: StreamPrinter | None = None
    on_delta = None
    if cfg.stream:
        printer = StreamPrinter(console)
        on_delta = printer.on_delta
    result = loop.run_turn(session, text, on_delta=on_delta)
    if printer is not None:
        printer.finish()
    if result.stopped_reason == "llm_error":
        console.error(result.final_text)
    elif printer is None or not printer.printed_answer:
        if result.final_text:
            console.answer(result.final_text)
    if result.truncated:
        console.info(f"（已达到最大步数 {cfg.max_steps}，提前收尾）")
    return result


def _format_session_line(meta: SessionMeta, current_id: str) -> str:
    mark = "*" if meta.session_id == current_id else " "
    updated = time.strftime("%m-%d %H:%M", time.localtime(meta.updated_at))
    return f"{mark} {meta.session_id}  {meta.title}  轮数={meta.turn_count}  更新={updated}"


def handle_command(
    line: str,
    session: Session,
    store: SessionStore,
    loop: AgentLoop,
    console: Console,
    cfg: Config,
) -> tuple[bool, Session]:
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/exit", "/quit"):
        store.save(session)
        return False, session
    if cmd == "/help":
        console.info(HELP_TEXT)
    elif cmd == "/new":
        session = store.create(arg or None)
        console.info(f"已新建并切换到会话 {session.session_id}（{session.title}）")
    elif cmd == "/sessions":
        metas = store.list()
        if not metas:
            console.info("暂无会话")
        for meta in metas:
            console.info(_format_session_line(meta, session.session_id))
        for warning in store.warnings:
            console.error(warning)
        store.warnings.clear()
    elif cmd == "/switch":
        if not arg:
            console.error("用法：/switch <session_id>")
        else:
            try:
                session = store.load(arg)
                console.info(f"已切换到会话 {session.session_id}（{session.title}）")
            except MiniAgentError as exc:
                console.error(str(exc))
    elif cmd == "/rename":
        if not arg:
            console.error("用法：/rename <新标题>")
        else:
            session.title = arg[:40]
            store.save(session)
            console.info(f"已重命名为：{session.title}")
    elif cmd == "/history":
        count = int(arg) if arg.isdigit() else 10
        active = session.messages[session.summarized_until :]
        if session.summary:
            console.info(f"[摘要] {session.summary}")
        if count > 0:
            for msg in active[-count:]:
                label = msg.role if not msg.name else f"{msg.role}:{msg.name}"
                console.info(f"[{label}] {msg.content[:200]}")
    elif cmd == "/memory":
        store_mem = MemoryStore(cfg.data_dir, cfg.user)
        items = store_mem.load()
        console.info(f"会话摘要：{session.summary or '（无）'}")
        if not items:
            console.info("长期记忆：暂无")
        else:
            console.info("长期记忆：")
            for item in items:
                console.info(f"  - [{item.id}] {item.text}")
    elif cmd == "/trace":
        count = int(arg) if arg.isdigit() else 10
        events = read_trace(cfg.data_dir, session.session_id)[-count:] if count > 0 else []
        if not events:
            console.info("暂无 trace")
        for event in events:
            payload = json.dumps(event.get("payload", {}), ensure_ascii=False)
            console.info(f"{event.get('turn_id', '')}#{event.get('step', '')} {event.get('type')} {payload[:200]}")
    elif cmd == "/compact":
        changed = loop.force_compact(session)
        if changed:
            console.info(f"已压缩上下文，当前摘要：{session.summary}")
        else:
            console.info("当前没有可压缩的早期对话（至少需要保留最近 4 条消息）")
    else:
        console.error("未知命令，输入 /help 查看。")
    return True, session


def run_chat(
    cfg: Config,
    *,
    session_id: str | None = None,
    new_session: bool = False,
    console: Console | None = None,
) -> int:
    console = console or Console()
    store = SessionStore(cfg.data_dir, cfg.user)
    registry = load_builtin_tools()
    memory_store = MemoryStore(cfg.data_dir, cfg.user)
    llm = build_llm(cfg)
    loop = AgentLoop(cfg, llm, registry, store, memory_store, console=console)

    if session_id and not new_session:
        try:
            session = store.load(session_id)
        except MiniAgentError as exc:
            console.error(str(exc))
            return 2
    else:
        session = store.create()

    model_label = "mock(RuleLLM)" if cfg.llm_provider == "mock" else cfg.model
    console.info(
        f"MiniAgent 已启动 | 会话 {session.session_id}（{session.title}）| 模型 {model_label} | "
        f"模式 {cfg.mode} | 流式 {'开' if cfg.stream else '关'}"
    )
    console.info("输入 /help 查看命令，/exit 退出。")

    while True:
        try:
            line = input("你 › ").strip()
        except EOFError:
            break
        except KeyboardInterrupt:
            console.info("")
            continue
        if not line:
            continue
        if line.startswith("/"):
            keep_running, session = handle_command(line, session, store, loop, console, cfg)
            if not keep_running:
                break
            continue
        run_one_turn(loop, session, line, cfg, console)

    store.save(session)
    console.info("已保存，再见。")
    return 0


def run_once(cfg: Config, prompt: str, *, session_id: str | None = None, console: Console | None = None) -> int:
    console = console or Console()
    store = SessionStore(cfg.data_dir, cfg.user)
    registry = load_builtin_tools()
    memory_store = MemoryStore(cfg.data_dir, cfg.user)
    llm = build_llm(cfg)
    loop = AgentLoop(cfg, llm, registry, store, memory_store, console=console)
    try:
        session = store.load(session_id) if session_id else store.create()
    except MiniAgentError as exc:
        console.error(str(exc))
        return 2
    result = run_one_turn(loop, session, prompt, cfg, console)
    store.save(session)
    return 1 if result.stopped_reason == "llm_error" else 0


def run_doctor(cfg: Config, console: Console | None = None) -> int:
    console = console or Console()
    console.info(f"Python: {sys.version.split()[0]}")
    console.info(f"httpx: {httpx.__version__}")
    console.info(f"LLM provider: {cfg.llm_provider}")
    console.info(f"LLM_BASE_URL: {cfg.base_url}")
    console.info(f"LLM_MODEL: {cfg.model}")
    console.info(f"LLM_API_KEY: {cfg.masked_key()}")
    console.info(f"LLM_MODE: {cfg.mode} | STREAM: {cfg.stream} | MAX_STEPS: {cfg.max_steps} | CONTEXT_BUDGET: {cfg.context_budget}")
    console.info(f"数据目录: {Path(cfg.data_dir).resolve()}")

    writable = True
    try:
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        probe = cfg.data_dir / ".doctor_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        writable = False
    console.info(f"数据目录可写: {'是' if writable else '否'}")

    registry = load_builtin_tools()
    console.info(f"已注册工具（{len(registry.names())}）: {', '.join(registry.names())}")
    knowledge = Path(__file__).resolve().parent / "knowledge"
    console.info(f"离线语料: {'就绪' if knowledge.is_dir() else '缺失'}（{knowledge}）")
    if cfg.llm_provider == "openai" and not cfg.api_key:
        console.info("提示：未设置 LLM_API_KEY，可使用 `--llm mock` 离线演示，或配置 .env 后使用真实模型。")
    return 0
