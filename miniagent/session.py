"""会话模型与 JSON 持久化。"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .config import safe_user
from .errors import SessionCorruptError, SessionNotFoundError

_SID_RE = re.compile(r"^s_[A-Za-z0-9]+$")
_VALID_ROLES = {"system", "user", "assistant", "tool"}


@dataclass
class Message:
    role: str
    content: str
    name: str | None = None
    tool_call_id: str | None = None
    extra: dict | None = None
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        data: dict = {"role": self.role, "content": self.content, "ts": self.ts}
        if self.name:
            data["name"] = self.name
        if self.tool_call_id:
            data["tool_call_id"] = self.tool_call_id
        if self.extra:
            data["extra"] = self.extra
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Message":
        if not isinstance(data, dict):
            raise SessionCorruptError("消息条目必须为对象")
        role = data.get("role", "user")
        if role not in _VALID_ROLES:
            raise SessionCorruptError(f"消息 role 非法: {role!r}")
        content = data.get("content", "")
        if content is None:
            content = ""
        if not isinstance(content, str):
            raise SessionCorruptError("消息 content 必须为字符串")
        name = data.get("name")
        if name is not None and not isinstance(name, str):
            raise SessionCorruptError("消息 name 必须为字符串")
        tool_call_id = data.get("tool_call_id")
        if tool_call_id is not None and not isinstance(tool_call_id, str):
            raise SessionCorruptError("消息 tool_call_id 必须为字符串")
        extra = data.get("extra")
        if extra is not None and not isinstance(extra, dict):
            raise SessionCorruptError("消息 extra 必须为对象")
        try:
            ts = float(data.get("ts", time.time()))
        except (TypeError, ValueError) as exc:
            raise SessionCorruptError("消息 ts 非法") from exc
        return cls(
            role=role,
            content=content,
            name=name,
            tool_call_id=tool_call_id,
            extra=extra,
            ts=ts,
        )


@dataclass
class Session:
    session_id: str
    user: str = "default"
    title: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    messages: list[Message] = field(default_factory=list)
    summary: str = ""
    summarized_until: int = 0
    todo_state: list[dict] = field(default_factory=list)
    turn_count: int = 0

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "user": self.user,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "summary": self.summary,
            "summarized_until": self.summarized_until,
            "turn_count": self.turn_count,
            "todo_state": self.todo_state,
            "messages": [m.to_dict() for m in self.messages],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Session":
        if not isinstance(data, dict) or "session_id" not in data:
            raise SessionCorruptError("会话文件缺少必要字段")
        raw_messages = data.get("messages", [])
        if not isinstance(raw_messages, list) or any(not isinstance(m, dict) for m in raw_messages):
            raise SessionCorruptError("messages 字段格式非法")
        raw_todos = data.get("todo_state", [])
        if not isinstance(raw_todos, list):
            raise SessionCorruptError("todo_state 字段格式非法")
        messages = [Message.from_dict(m) for m in raw_messages]
        summarized_until = max(0, min(int(data.get("summarized_until", 0)), len(messages)))
        return cls(
            session_id=str(data["session_id"]),
            user=str(data.get("user", "default")),
            title=str(data.get("title", "")),
            created_at=float(data.get("created_at", 0.0)),
            updated_at=float(data.get("updated_at", 0.0)),
            messages=messages,
            summary=str(data.get("summary", "")),
            summarized_until=summarized_until,
            todo_state=raw_todos,
            turn_count=int(data.get("turn_count", 0)),
        )


@dataclass
class SessionMeta:
    session_id: str
    title: str
    turn_count: int
    updated_at: float


class SessionStore:
    def __init__(self, data_dir: Path | str, user: str = "default"):
        self.user = safe_user(user)
        self.dir = Path(data_dir) / "sessions" / self.user
        self.dir.mkdir(parents=True, exist_ok=True)
        self.warnings: list[str] = []

    def _path(self, session_id: str) -> Path:
        if not isinstance(session_id, str) or not _SID_RE.match(session_id):
            raise SessionNotFoundError(f"会话 ID 非法或不存在: {session_id}")
        return self.dir / f"{session_id}.json"

    def create(self, title: str | None = None) -> Session:
        now = time.time()
        session = Session(
            session_id="s_" + uuid.uuid4().hex[:8],
            user=self.user,
            title=title or f"新会话 {time.strftime('%Y-%m-%d %H:%M')}",
            created_at=now,
            updated_at=now,
        )
        self.save(session)
        return session

    def load(self, session_id: str) -> Session:
        path = self._path(session_id)
        if not path.is_file():
            raise SessionNotFoundError(f"会话不存在: {session_id}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Session.from_dict(data)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SessionCorruptError(f"会话文件损坏: {session_id}: {exc}") from exc

    def save(self, session: Session) -> None:
        session.updated_at = time.time()
        path = self._path(session.session_id)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(session.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def list(self) -> list[SessionMeta]:
        metas: list[SessionMeta] = []
        for path in sorted(self.dir.glob("s_*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                session = Session.from_dict(data)
                metas.append(
                    SessionMeta(
                        session_id=session.session_id,
                        title=session.title,
                        turn_count=session.turn_count,
                        updated_at=session.updated_at,
                    )
                )
            except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError, SessionCorruptError) as exc:
                self.warnings.append(f"跳过损坏的会话文件 {path.name}: {exc}")
        metas.sort(key=lambda meta: meta.updated_at, reverse=True)
        return metas
