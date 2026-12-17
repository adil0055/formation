"""The model interface every provider implements: plain text in, text out."""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class ProviderError(RuntimeError):
    pass


@dataclass
class Message:
    role: str  # "user" | "assistant"
    text: str
    images: list[bytes] = field(default_factory=list)  # PNG bytes


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    ms: float = 0.0
    model: str = ""


class Provider(ABC):
    """One model endpoint. Instances are used by one thread at a time."""

    vendor: str = ""
    supports_images: bool = True
    stateful: bool = False  # True when the provider keeps the history itself

    def __init__(self, model: str) -> None:
        self.model = model

    @property
    def spec(self) -> str:
        return f"{self.vendor}:{self.model}"

    @abstractmethod
    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply: ...

    def fork(self) -> "Provider":
        """A fresh instance for another agent (no shared conversation state)."""
        return type(self)(self.model)

    def warm(self, system: str, n: int = 1) -> None:
        """Get ready for n turns with this system prompt (the Claude Code CLI starts processes)."""

    def close(self) -> None:
        pass


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def post_json(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float = 90.0) -> dict[str, Any]:
    """POST JSON with the standard library; raise ProviderError with the API's own words."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "formation-agent/0.1")
    for key, value in headers.items():
        req.add_header(key, value)
    last: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            if exc.code in (429, 500, 502, 503, 504, 529) and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                last = ProviderError(f"HTTP {exc.code}: {detail}")
                continue
            raise ProviderError(f"HTTP {exc.code} from {url.split('?')[0]}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = ProviderError(f"cannot reach {url.split('?')[0]}: {exc}")
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
    raise last or ProviderError("request failed")
