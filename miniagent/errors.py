"""异常类型。"""

from __future__ import annotations


class MiniAgentError(Exception):
    """所有自定义异常的基类。"""


class ToolRegistrationError(MiniAgentError):
    pass


class ToolError(MiniAgentError):
    """工具主动抛出的结构化错误，会转成 ok=false 的 ToolResult。"""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


class SessionNotFoundError(MiniAgentError):
    pass


class SessionCorruptError(MiniAgentError):
    pass


class LLMError(MiniAgentError):
    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status = status


class LLMUnavailableError(MiniAgentError):
    """重试耗尽或遇到不可重试错误后，主循环看到的统一异常。"""


class ScriptedExhaustedError(MiniAgentError):
    """测试脚本耗尽，用来让用例立即失败而不是静默返回。"""
