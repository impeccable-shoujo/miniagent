"""长期记忆：抽取、持久化、词项重合度召回。"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config, safe_user
from .parser import strip_code_fence
from .session import Message
from .textutil import tokenize
from .trace import Tracer

EXTRACT_PROMPT = """你是一个用户记忆抽取器。请从下面这轮对话中抽取关于用户的长期稳定事实（例如姓名、职业、所在城市、偏好、长期目标、重要约定）。
不要抽取一次性请求或临时信息。
只输出 JSON 数组，每项形如 {"text": "事实描述", "tags": ["标签"]}；没有可抽取的内容时输出 []。不要输出其他文字。"""

_NORMALIZE_RE = re.compile(r"[\s，。！？、；：,.!?;:]+")


@dataclass
class MemoryItem:
    id: str
    text: str
    tags: list[str] = field(default_factory=list)
    created_at: float = 0.0
    source_session: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "tags": self.tags,
            "created_at": self.created_at,
            "source_session": self.source_session,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MemoryItem":
        return cls(
            id=str(data.get("id", "m_" + uuid.uuid4().hex[:8])),
            text=str(data.get("text", "")),
            tags=[str(t) for t in data.get("tags", [])],
            created_at=float(data.get("created_at", 0.0)),
            source_session=str(data.get("source_session", "")),
        )


def _normalize(text: str) -> str:
    return _NORMALIZE_RE.sub("", text.lower())


class MemoryStore:
    def __init__(self, data_dir: Path | str, user: str = "default"):
        self.user = safe_user(user)
        self.dir = Path(data_dir) / "memory"
        self.path = self.dir / f"{self.user}.json"
        self._items: list[MemoryItem] | None = None

    def load(self) -> list[MemoryItem]:
        if self._items is not None:
            return self._items
        if not self.path.is_file():
            self._items = []
            return self._items
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            raw_items = data.get("items", [])
            self._items = [MemoryItem.from_dict(item) for item in raw_items if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError, TypeError, ValueError, AttributeError):
            self._items = []
        return self._items

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        items = self.load()
        payload = {"user": self.user, "items": [item.to_dict() for item in items]}
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, items: list[MemoryItem]) -> int:
        existing = self.load()
        seen = {_normalize(item.text) for item in existing}
        added = 0
        for item in items:
            key = _normalize(item.text)
            if not key or key in seen:
                continue
            seen.add(key)
            existing.append(item)
            added += 1
        if added:
            self.save()
        return added

    def recall(self, query: str, top_k: int = 3) -> list[MemoryItem]:
        if top_k <= 0:
            return []
        query_tokens = tokenize(query)
        if not query_tokens:
            return []
        scored: list[tuple[float, float, MemoryItem]] = []
        for item in self.load():
            item_tokens = tokenize(item.text + " " + " ".join(item.tags))
            overlap = len(query_tokens & item_tokens)
            lowered = item.text.lower()
            bonus = 0.5 if any(token in lowered for token in query_tokens) else 0.0
            score = overlap + bonus
            if score > 0:
                scored.append((score, item.created_at, item))
        scored.sort(key=lambda entry: (-entry[0], -entry[1]))
        return [item for _, _, item in scored[:top_k]]


def parse_memory_items(text: str, source_session: str = "") -> list[MemoryItem]:
    cleaned = strip_code_fence(text or "")
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end <= start:
        return []
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    items: list[MemoryItem] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        content = str(entry.get("text", "")).strip()
        if not content or len(content) > 100:
            continue
        raw_tags = entry.get("tags")
        tags = (
            [str(t).strip() for t in raw_tags if isinstance(t, (str, int, float)) and str(t).strip()]
            if isinstance(raw_tags, list)
            else []
        )
        items.append(
            MemoryItem(
                id="m_" + uuid.uuid4().hex[:8],
                text=content,
                tags=tags,
                created_at=time.time(),
                source_session=source_session,
            )
        )
    return items


def extract_memories(
    llm: Any,
    store: MemoryStore,
    session_id: str,
    user_input: str,
    final_text: str,
    cfg: Config,
    tracer: Tracer,
) -> int:
    if not cfg.memory_enabled or not final_text.strip():
        return 0
    try:
        result = llm.complete(
            [
                Message(role="system", content=EXTRACT_PROMPT),
                Message(role="user", content=f"用户：{user_input}\n助手：{final_text}"),
            ],
            purpose="memory",
        )
        items = parse_memory_items(result.text or "", source_session=session_id)
        added = store.add(items)
        tracer.emit("memory_extract", added=added, error=None)
        return added
    except Exception as exc:
        # 记忆抽取是增强能力，任何失败都不能影响主流程
        tracer.emit("memory_extract", added=0, error=str(exc))
        return 0
