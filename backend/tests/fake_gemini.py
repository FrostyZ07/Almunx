"""A stand-in for Gemini's HTTP API, so tests run the real SDK without a key or quota."""

import json
from collections.abc import Callable
from typing import Any

import httpx2 as httpx
from google import genai
from google.genai import types

USAGE = {
    "total_input_tokens": 9000,
    "total_cached_tokens": 8000,
    "total_output_tokens": 100,
    "total_thought_tokens": 50,
    "total_tokens": 9150,
}


def text_reply(text: str) -> dict[str, Any]:
    step = {"type": "model_output", "content": [{"type": "text", "text": text}]}
    return {"id": "x", "status": "completed", "steps": [step], "usage": USAGE}


def tool_reply(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    thought = {"type": "thought", "signature": "c2lnbmF0dXJl"}
    call = {"type": "function_call", "id": "call-1", "name": name, "arguments": arguments}
    return {"id": "x", "status": "requires_action", "steps": [thought, call], "usage": USAGE}


class FakeGemini:
    """Gives queued replies in order (an int is an HTTP error), then uses default."""

    def __init__(self, *replies: dict | int, default: Callable[[dict], dict | int] | None = None):
        self.replies = list(replies)
        self.default = default or (lambda request: text_reply("Hello! How can I help?"))
        self.requests: list[dict[str, Any]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        reply = self.replies.pop(0) if self.replies else self.default(body)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"code": reply, "message": "fake"}})
        return httpx.Response(200, json=reply)

    def client(self) -> genai.Client:
        return genai.Client(
            api_key="fake",
            http_options=types.HttpOptions(
                httpx_client=httpx.Client(transport=httpx.MockTransport(self.handle)),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
