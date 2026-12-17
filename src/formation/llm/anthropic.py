"""Anthropic Messages API (Claude), with prompt caching on the system prompt."""

from __future__ import annotations

import os
import time

from .base import Message, Provider, ProviderError, Reply, b64, post_json


class AnthropicProvider(Provider):
    vendor = "anthropic"

    def __init__(self, model: str) -> None:
        super().__init__(model)
        self.key = os.environ.get("ANTHROPIC_API_KEY", "")
        self.base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
        if not self.key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")

    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply:
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [self._message(m) for m in messages],
        }
        started = time.perf_counter()
        data = post_json(
            f"{self.base}/v1/messages",
            body,
            {"x-api-key": self.key, "anthropic-version": "2023-06-01"},
        )
        text = "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")
        usage = data.get("usage", {})
        return Reply(
            text=text,
            input_tokens=int(usage.get("input_tokens", 0))
            + int(usage.get("cache_read_input_tokens", 0))
            + int(usage.get("cache_creation_input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            ms=(time.perf_counter() - started) * 1000,
            model=data.get("model", self.model),
        )

    @staticmethod
    def _message(m: Message) -> dict:
        content: list[dict] = []
        for png in m.images:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64(png)}})
        content.append({"type": "text", "text": m.text or "."})
        return {"role": m.role, "content": content}
