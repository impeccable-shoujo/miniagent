from __future__ import annotations

import json

import httpx
import pytest

from miniagent.config import Config
from miniagent.errors import LLMError
from miniagent.llm import OpenAICompatClient, _to_openai_messages
from miniagent.session import Message


def _cfg(**overrides) -> Config:
    base = dict(api_key="sk-test", base_url="https://mock.local/v1", model="mock-model", stream=True)
    base.update(overrides)
    return Config(**base)


def _sse(*events) -> bytes:
    lines: list[str] = []
    for event in events:
        lines.append("data: " + (event if isinstance(event, str) else json.dumps(event, ensure_ascii=False)))
        lines.append("")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _client(handler, **cfg_overrides) -> OpenAICompatClient:
    return OpenAICompatClient(_cfg(**cfg_overrides), transport=httpx.MockTransport(handler))


def test_stream_assembles_chunks_and_reports_first_token():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        body = _sse(
            {"choices": [{"delta": {"content": "<thought>想"}}]},
            {"choices": [{"delta": {"content": "一想</thought>"}}]},
            {"choices": [{"delta": {"content": "<final>你好</final>"}}]},
            "[DONE]",
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    deltas: list[str] = []
    res = _client(handler).complete([Message(role="user", content="hi")], on_delta=deltas.append)
    assert res.text == "<thought>想一想</thought><final>你好</final>"
    assert "".join(deltas) == res.text
    assert res.streamed is True
    assert res.chunks == 3
    assert res.first_token_ms is not None
    assert captured["payload"]["stream"] is True
    assert captured["payload"]["messages"] == [{"role": "user", "content": "hi"}]


def test_done_terminates_stream():
    def handler(request: httpx.Request) -> httpx.Response:
        body = _sse(
            {"choices": [{"delta": {"content": "A"}}]},
            "[DONE]",
            {"choices": [{"delta": {"content": "B"}}]},
        )
        return httpx.Response(200, content=body)

    res = _client(handler).complete([Message(role="user", content="hi")])
    assert res.text == "A"


def test_stream_tool_call_delta_aggregation():
    def handler(request: httpx.Request) -> httpx.Response:
        body = _sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_abc",
                                    "type": "function",
                                    "function": {"name": "weather", "arguments": '{"city":'},
                                }
                            ]
                        }
                    }
                ]
            },
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"广州"}'}}]}}]},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    res = _client(handler).complete([Message(role="user", content="天气")], tools=[{"name": "weather"}])
    assert len(res.native_tool_calls) == 1
    call = res.native_tool_calls[0]
    assert call.id == "call_abc" and call.name == "weather" and call.arguments == {"city": "广州"}


def test_non_stream_request_parses_content_and_tool_calls():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {"id": "call_1", "type": "function", "function": {"name": "calculator", "arguments": '{"expression": "1+1"}'}}
                            ],
                        }
                    }
                ]
            },
        )

    res = _client(handler, stream=False).complete([Message(role="user", content="1+1")], tools=[{"name": "calculator"}])
    assert "stream" not in captured["payload"]
    assert captured["payload"]["tool_choice"] == "auto"
    assert res.streamed is False
    assert res.native_tool_calls[0].name == "calculator"
    assert res.native_tool_calls[0].arguments == {"expression": "1+1"}


@pytest.mark.parametrize("status", [429, 500, 503])
def test_retryable_status_errors(status):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "busy"})

    with pytest.raises(LLMError) as exc_info:
        _client(handler).complete([Message(role="user", content="hi")])
    assert exc_info.value.retryable is True
    assert exc_info.value.status == status


def test_non_retryable_4xx():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad request"})

    with pytest.raises(LLMError) as exc_info:
        _client(handler).complete([Message(role="user", content="hi")])
    assert exc_info.value.retryable is False
    assert exc_info.value.status == 400


def test_network_error_is_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(LLMError) as exc_info:
        _client(handler).complete([Message(role="user", content="hi")])
    assert exc_info.value.retryable is True


def test_malformed_sse_line_is_skipped():
    def handler(request: httpx.Request) -> httpx.Response:
        body = (
            b'data: {"choices":[{"delta":{"content":"A"}}]}\n\n'
            b"data: {not valid json}\n\n"
            b'data: {"choices":[{"delta":{"content":"B"}}]}\n\n'
            b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body)

    res = _client(handler).complete([Message(role="user", content="hi")])
    assert res.text == "AB"


def test_mid_stream_error_is_retryable():
    def broken():
        yield b'data: {"choices":[{"delta":{"content":"A"}}]}\n\n'
        raise httpx.ReadError("connection dropped")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=broken())

    with pytest.raises(LLMError) as exc_info:
        _client(handler).complete([Message(role="user", content="hi")], on_delta=lambda chunk: None)
    assert exc_info.value.retryable is True


def test_tool_message_conversion_text_and_native():
    text_messages = [
        Message(role="user", content="hi"),
        Message(role="assistant", content='<tool_call>{"name": "weather", "arguments": {"city": "广州"}}</tool_call>'),
        Message(role="tool", name="weather", content='{"ok": true}', tool_call_id="call_0"),
    ]
    converted = _to_openai_messages(text_messages)
    assert converted[2]["role"] == "user"
    assert "[tool_result name=weather]" in converted[2]["content"]

    native_assistant = Message(
        role="assistant",
        content="",
        extra={"tool_calls": [{"id": "call_x", "type": "function", "function": {"name": "weather", "arguments": "{}"}}]},
    )
    native_messages = [
        Message(role="user", content="hi"),
        native_assistant,
        Message(role="tool", name="weather", content='{"ok": true}', tool_call_id="call_x"),
    ]
    converted_native = _to_openai_messages(native_messages)
    assert converted_native[1]["tool_calls"][0]["id"] == "call_x"
    assert converted_native[2] == {"role": "tool", "tool_call_id": "call_x", "content": '{"ok": true}'}
