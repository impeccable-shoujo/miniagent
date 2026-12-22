"""read_docs：读取 knowledge/docs 下的 Markdown 文档。"""

from __future__ import annotations

from pathlib import Path

from ..errors import ToolError
from . import ToolContext, ToolRegistry, ToolSpec

DESCRIPTION = "读取知识库文档；不传 doc_name 时列出全部可用文档"
PARAMETERS = {
    "type": "object",
    "properties": {
        "doc_name": {"type": "string", "maxLength": 100},
    },
    "required": [],
}

MAX_CHARS = 4000
_DOCS_DIR = Path(__file__).resolve().parents[2] / "knowledge" / "docs"


def _resolve_doc(doc_name: str) -> Path:
    if "/" in doc_name or "\\" in doc_name or ".." in doc_name or Path(doc_name).name != doc_name:
        raise ToolError("文档名非法：不允许包含路径", hint="请只传文档文件名，例如 miniagent_intro.md")
    base = _DOCS_DIR.resolve()
    target = (base / doc_name).resolve()
    if not target.is_relative_to(base):
        raise ToolError("文档名非法：超出知识库目录")
    return target


def run(args: dict, ctx: ToolContext) -> dict:
    doc_name = str(args.get("doc_name", "")).strip()
    if not doc_name or doc_name == "*":
        if not _DOCS_DIR.is_dir():
            return {"docs": []}
        docs = sorted(p.name for p in _DOCS_DIR.glob("*.md"))
        return {"docs": docs}

    target = _resolve_doc(doc_name)
    if not target.is_file():
        available = sorted(p.name for p in _DOCS_DIR.glob("*.md")) if _DOCS_DIR.is_dir() else []
        raise ToolError(f"文档不存在: {doc_name}", hint=f"可用文档: {', '.join(available) or '无'}")
    content = target.read_text(encoding="utf-8")
    truncated = len(content) > MAX_CHARS
    if truncated:
        content = content[:MAX_CHARS] + "\n…[已截断]"
    return {"doc_name": doc_name, "content": content, "truncated": truncated}


def register(registry: ToolRegistry) -> None:
    registry.register(ToolSpec("read_docs", DESCRIPTION, PARAMETERS, run))
