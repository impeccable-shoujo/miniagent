"""search：基于离线语料的 mock 搜索，按词项重合度打分。"""

from __future__ import annotations

import json
from pathlib import Path

from ..errors import ToolError
from ..textutil import tokenize
from . import ToolContext, ToolRegistry, ToolSpec

DESCRIPTION = "搜索知识库，返回与查询最相关的若干条结果（离线 mock 语料）"
PARAMETERS = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "minLength": 1, "maxLength": 100},
        "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
    },
    "required": ["query"],
}

_CORPUS_PATH = Path(__file__).resolve().parents[1] / "knowledge" / "search_corpus.json"


def _load_corpus() -> list[dict]:
    if not _CORPUS_PATH.is_file():
        raise ToolError("搜索语料缺失", hint="请确认 miniagent/knowledge/search_corpus.json 存在")
    try:
        data = json.loads(_CORPUS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ToolError(f"搜索语料读取失败: {exc}") from exc
    return data if isinstance(data, list) else []


def run(args: dict, ctx: ToolContext) -> dict:
    query = args["query"].strip()
    top_k = int(args.get("top_k", 3))
    q_tokens = tokenize(query)
    if not q_tokens:
        raise ToolError("查询词为空或无法分词")

    scored: list[tuple[float, dict]] = []
    lowered_query = query.lower()
    for item in _load_corpus():
        title = str(item.get("title", ""))
        content = str(item.get("content", ""))
        tags = " ".join(str(t) for t in item.get("tags", []))
        score = 0.0
        score += 3 * len(q_tokens & tokenize(title))
        score += 2 * len(q_tokens & tokenize(tags))
        score += 1 * len(q_tokens & tokenize(content))
        if lowered_query in title.lower() or lowered_query in content.lower():
            score += 1
        if score > 0:
            scored.append((score, item))

    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id", ""))))
    results = []
    for score, item in scored[:top_k]:
        content = str(item.get("content", ""))
        snippet = content[:80] + ("…" if len(content) > 80 else "")
        results.append({"title": item.get("title", ""), "snippet": snippet, "score": score})
    payload: dict = {"results": results, "total": len(results)}
    if not results:
        payload["note"] = "未找到相关内容"
    return payload


def register(registry: ToolRegistry) -> None:
    registry.register(ToolSpec("search", DESCRIPTION, PARAMETERS, run))
