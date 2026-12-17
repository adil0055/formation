"""OpenAI Chat Completions and every server that speaks it.

openai, openrouter, groq, deepseek, xai, mistral, together, fireworks, ollama,
lmstudio, vllm, or any base URL with `openai-compatible:MODEL@http://host/v1`.
"""

from __future__ import annotations

import os
import time

from .base import Message, Provider, ProviderError, Reply, b64, post_json

VENDORS: dict[str, tuple[str, str]] = {
    # vendor: (base URL, API key variable; empty means no key needed)
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
    "xai": ("https://api.x.ai/v1", "XAI_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "together": ("https://api.together.xyz/v1", "TOGETHER_API_KEY"),
    "fireworks": ("https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY"),
    "ollama": ("http://127.0.0.1:11434/v1", ""),
    "lmstudio": ("http://127.0.0.1:1234/v1", ""),
    "vllm": ("http://127.0.0.1:8000/v1", ""),
}


class OpenAICompatProvider(Provider):
    def __init__(self, model: str, vendor: str = "openai", base_url: str | None = None) -> None:
        super().__init__(model)
        self.vendor = vendor
        default_base, key_var = VENDORS.get(vendor, ("", "OPENAI_API_KEY"))
        env_base = os.environ.get(f"FORMATION_{vendor.upper().replace('-', '_')}_BASE_URL")
        self.base = (base_url or env_base or default_base).rstrip("/")
        if not self.base:
            raise ProviderError(f"no base URL for {vendor}: use openai-compatible:MODEL@http://host/v1")
        self.key = os.environ.get(key_var, "") if key_var else os.environ.get("FORMATION_API_KEY", "")
        if key_var and not self.key:
            raise ProviderError(f"{key_var} is not set")
        self.supports_images = os.environ.get("FORMATION_TEXT_ONLY", "") == ""

    def fork(self) -> "OpenAICompatProvider":
        return OpenAICompatProvider(self.model, self.vendor, self.base)

    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply:
        payload_msgs: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m.images and self.supports_images:
                parts: list[dict] = [{"type": "text", "text": m.text or "."}]
                for png in m.images:
                    parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64(png)}"}})
                payload_msgs.append({"role": m.role, "content": parts})
            else:
                payload_msgs.append({"role": m.role, "content": m.text or "."})
        body: dict = {"model": self.model, "messages": payload_msgs}
        if self.vendor == "openai":
            body["max_completion_tokens"] = max(max_tokens, 1200)  # reasoning models count thinking here
        else:
            body["max_tokens"] = max_tokens
            body["temperature"] = 0
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        if self.vendor == "openrouter":
            headers["X-Title"] = "Formation"
        started = time.perf_counter()
        data = post_json(f"{self.base}/chat/completions", body, headers)
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"{self.spec}: empty answer {str(data)[:200]}")
        content = choices[0].get("message", {}).get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        usage = data.get("usage") or {}
        return Reply(
            text=content,
            input_tokens=int(usage.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage.get("completion_tokens", 0) or 0),
            ms=(time.perf_counter() - started) * 1000,
            model=data.get("model", self.model),
        )
