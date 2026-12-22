"""环境变量配置。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

_USER_UNSAFE_RE = re.compile(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+")


def safe_user(user: str) -> str:
    """把用户标识收敛成安全的单层目录名，避免 --user 携带路径穿越字符。"""
    cleaned = _USER_UNSAFE_RE.sub("_", (user or "").strip()).strip("_")
    return cleaned[:40] or "default"


def _load_dotenv(path: Path) -> None:
    """极简 .env 解析：只补环境里没有的键，不覆盖已有环境变量。"""
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


def _env_int(name: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
    try:
        value = int(os.environ.get(name, "").strip())
    except ValueError:
        value = default
    if lo is not None:
        value = max(lo, value)
    if hi is not None:
        value = min(hi, value)
    return value


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip())
    except ValueError:
        return default


@dataclass
class Config:
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    mode: str = "auto"
    stream: bool = True
    max_steps: int = 8
    context_budget: int = 6000
    memory_top_k: int = 3
    memory_enabled: bool = True
    data_dir: Path = Path("data")
    user: str = "default"
    llm_provider: str = "openai"
    temperature: float = 0.2
    request_timeout: float = 60.0
    verbose: bool = False

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "Config":
        _load_dotenv(Path(env_file))
        mode = os.environ.get("LLM_MODE", "auto").strip().lower()
        if mode not in {"auto", "text", "native"}:
            mode = "auto"
        provider = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
        if provider not in {"openai", "mock"}:
            provider = "openai"
        return cls(
            api_key=os.environ.get("LLM_API_KEY", "").strip(),
            base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
            model=os.environ.get("LLM_MODEL", "gpt-4o-mini").strip(),
            mode=mode,
            stream=_env_bool("STREAM", True),
            max_steps=_env_int("MAX_STEPS", 8, lo=1, hi=30),
            context_budget=_env_int("CONTEXT_BUDGET", 6000, lo=500),
            memory_top_k=_env_int("MEMORY_TOP_K", 3, lo=0, hi=20),
            memory_enabled=_env_bool("MEMORY_ENABLED", True),
            data_dir=Path(os.environ.get("MINIAGENT_DATA_DIR", "data")),
            user=safe_user(os.environ.get("MINIAGENT_USER", "default")),
            llm_provider=provider,
            temperature=_env_float("LLM_TEMPERATURE", 0.2),
            request_timeout=_env_float("REQUEST_TIMEOUT", 60.0),
            verbose=_env_bool("VERBOSE", False),
        )

    def masked_key(self) -> str:
        if not self.api_key:
            return "(未设置)"
        if len(self.api_key) <= 8:
            return "****"
        return f"{self.api_key[:3]}****{self.api_key[-4:]}"
