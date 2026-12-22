"""文本工具：token 估算与分词，供上下文压缩、记忆召回、搜索共用。"""

from __future__ import annotations

import math
import re

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_WORD_RE = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> set[str]:
    """ASCII 按单词切，连续中文按二元组切，用于词项重合度打分。"""
    lowered = text.lower()
    tokens = set(_WORD_RE.findall(lowered))
    for seg in _CJK_RE.findall(lowered):
        if len(seg) == 1:
            tokens.add(seg)
        else:
            for i in range(len(seg) - 1):
                tokens.add(seg[i : i + 2])
    return tokens


def estimate_tokens(text: str) -> int:
    """保守估算：中文 1 token/字，其余 4 字符/token。"""
    if not text:
        return 0
    cjk = sum(len(seg) for seg in _CJK_RE.findall(text))
    other = len(text) - cjk
    return math.ceil(cjk + other / 4)
