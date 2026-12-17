"""Google Gemini generateContent API."""

from __future__ import annotations

import os
import time

from .base import Message, Provider, ProviderError, Reply, b64, post_json


class GeminiProvider(Provider):
    vendor = "gemini"

    def __init__(self, model: str) -> None:
        super().__init__(model)
        self.key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
        if not self.key:
            raise ProviderError("GEMINI_API_KEY is not set")

    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply:
        contents = []
        for m in messages:
            parts: list[dict] = [{"inline_data": {"mime_type": "image/png", "data": b64(png)}} for png in m.images]
            parts.append({"text": m.text or "."})
            contents.append({"role": "model" if m.role == "assistant" else "user", "parts": parts})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max(max_tokens, 1024), "temperature": 0},
        }
        started = time.perf_counter()
        data = post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            body,
            {"x-goog-api-key": self.key},
        )
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError(f"{self.spec}: no answer {str(data)[:200]}")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        usage = data.get("usageMetadata", {})
        return Reply(
            text=text,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0)),
            ms=(time.perf_counter() - started) * 1000,
            model=self.model,
        )
