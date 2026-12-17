"""Model providers, picked with one `vendor:model` string.

    anthropic:claude-haiku-5-5      openai:gpt-6-luna        gemini:gemini-3.1-flash-lite
    openrouter:anthropic/claude-haiku-5.5                     ollama:qwen3-vl:8b
    claude-cli:haiku   (your Claude Code login, no key)       demo (offline, scripted)
"""

from __future__ import annotations

import os
import urllib.request

from .base import Message, Provider, ProviderError, Reply
from .claude_cli import claude_path

DEFAULT_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "openai": "gpt-6-luna",
    "gemini": "gemini-3.1-flash-lite",
    "openrouter": "anthropic/claude-haiku-5.5",
    "groq": "meta-llama/llama-4-scout-17b-16e-instruct",
    "claude-cli": "haiku",
}

KEY_VARS = [
    ("ANTHROPIC_API_KEY", "anthropic"),
    ("OPENAI_API_KEY", "openai"),
    ("GEMINI_API_KEY", "gemini"),
    ("GOOGLE_API_KEY", "gemini"),
    ("OPENROUTER_API_KEY", "openrouter"),
]


def make_provider(spec: str) -> Provider:
    spec = spec.strip()
    vendor, _, model = spec.partition(":")
    vendor = vendor.lower()
    if vendor in {"claude", "anthropic"}:
        from .anthropic import AnthropicProvider

        return AnthropicProvider(model or DEFAULT_MODELS["anthropic"])
    if vendor in {"gemini", "google"}:
        from .gemini import GeminiProvider

        return GeminiProvider(model or DEFAULT_MODELS["gemini"])
    if vendor in {"claude-cli", "claude-code", "cc"}:
        from .claude_cli import ClaudeCLIProvider

        return ClaudeCLIProvider(model or "haiku")
    if vendor == "demo":
        from .scripted import DemoBrain

        return DemoBrain()
    if vendor == "scripted":
        from .scripted import ScriptedProvider

        return ScriptedProvider(model or "default")
    if vendor in {"openai-compatible", "custom"}:
        from .openai_compat import OpenAICompatProvider

        name, _, base = model.partition("@")
        if not base:
            raise ProviderError("use openai-compatible:MODEL@http://host:port/v1")
        return OpenAICompatProvider(name, "custom", base)
    from .openai_compat import VENDORS, OpenAICompatProvider

    if vendor in VENDORS:
        return OpenAICompatProvider(model or DEFAULT_MODELS.get(vendor, ""), vendor)
    raise ProviderError(f"unknown model vendor {vendor!r}: try anthropic:, openai:, gemini:, openrouter:, ollama:, claude-cli: or demo")


def _ollama_model() -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.4) as resp:
            import json

            models = [m.get("name", "") for m in json.loads(resp.read()).get("models", [])]
    except Exception:  # noqa: BLE001
        return None
    preferred = [m for m in models if any(k in m for k in ("vl", "vision", "qwen3", "gemma3", "llama4"))]
    return (preferred or models or [None])[0]


def auto_spec() -> tuple[str, str]:
    """The model to use when none was given, and why it was picked."""
    env = os.environ.get("FORMATION_MODEL", "").strip()
    if env:
        return env, "FORMATION_MODEL"
    for var, vendor in KEY_VARS:
        if os.environ.get(var):
            return f"{vendor}:{DEFAULT_MODELS[vendor]}", f"{var} is set"
    if claude_path():
        return "claude-cli:haiku", "Claude Code is installed (uses your Claude login, no API key)"
    model = _ollama_model()
    if model:
        return f"ollama:{model}", "Ollama is running"
    return "demo", "no model found: running the offline demo brain"


__all__ = ["Message", "Provider", "ProviderError", "Reply", "make_provider", "auto_spec", "DEFAULT_MODELS"]
