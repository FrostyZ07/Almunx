"""A stand-in for Gemini's HTTP API, so tests run the real SDK without a key or quota."""

import hashlib
import json
import math
import re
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


def word_vector(text: str) -> list[float]:
    """Texts that share words get similar vectors. Enough to run the real search, not to judge it."""
    vector = [0.0] * 768
    text = re.sub(r"^(task: .*? \| query: |title: )", "", text)
    for word in re.findall(r"[a-z0-9]{4,}", text.lower()):
        vector[int(hashlib.md5(word[:6].encode()).hexdigest(), 16) % 768] += 1
    length = math.sqrt(sum(x * x for x in vector)) or 1
    return [x / length for x in vector] if any(vector) else [1 / math.sqrt(768)] * 768


class FakeGemini:
    """Gives queued replies in order (an int is an HTTP error), then uses default.

    Embedding calls are kept apart in embedded, one list of texts per call. Queue errors for them
    in embed_errors. Reply checks are kept apart too, in checked: they pass unless verdicts has a
    problem (text) or an HTTP error (int) queued.
    """

    def __init__(self, *replies: dict | int, default: Callable[[dict], dict | int] | None = None):
        self.replies = list(replies)
        self.default = default or (lambda request: text_reply("Hello! How can I help?"))
        self.requests: list[dict[str, Any]] = []
        self.embedded: list[list[str]] = []
        self.embed_errors: list[int] = []
        self.checked: list[dict[str, Any]] = []
        self.verdicts: list[str | int] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith("EmbedContents"):
            return self._embed(body)
        if "supported" in json.dumps(body.get("response_format", {})):
            return self._check(body)
        self.requests.append(body)
        reply = self.replies.pop(0) if self.replies else self.default(body)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"code": reply, "message": "fake"}})
        return httpx.Response(200, json=reply)

    def _check(self, body: dict[str, Any]) -> httpx.Response:
        self.checked.append(json.loads(body["input"]))
        verdict = self.verdicts.pop(0) if self.verdicts else ""
        if isinstance(verdict, int):
            return httpx.Response(verdict, json={"error": {"code": verdict, "message": "fake"}})
        answer = json.dumps({"problem": verdict, "supported": not verdict})
        return httpx.Response(200, json=text_reply(answer))

    def _embed(self, body: dict[str, Any]) -> httpx.Response:
        # Like the real API: one vector per request, however many parts it has.
        texts = [" ".join(p["text"] for p in r["content"]["parts"]) for r in body["requests"]]
        self.embedded.append(texts)
        if self.embed_errors:
            code = self.embed_errors.pop(0)
            return httpx.Response(code, json={"error": {"code": code, "message": "fake"}})
        vectors = [{"values": word_vector(text)} for text in texts]
        tokens = sum(len(text) for text in texts) // 4
        return httpx.Response(
            200, json={"embeddings": vectors, "usageMetadata": {"promptTokenCount": tokens}}
        )

    def client(self) -> genai.Client:
        return genai.Client(
            api_key="fake",
            http_options=types.HttpOptions(
                httpx_client=httpx.Client(transport=httpx.MockTransport(self.handle)),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
