"""OpenAI-compatible chat client used by every faculty member.

The same code talks to a hosted open-weights endpoint during development and
to our own vLLM deployment on Vast Serverless during real runs; only the base
URL and key change.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

# USD per 1M tokens (input, output). Our own Vast deployment is billed by GPU
# time through the ledger instead, so its token price is zero here.
PRICES = {
    "inkling-2-mini": (0.12, 0.50),
    "qwen-3-8-27b": (0.45, 3.20),
    "google-gemma-4-26b-a4b-it": (0.13, 0.40),
    "deepseek-v4-1-flash": (0.30, 1.20),
    "z-ai-glm-5-3-flash": (0.15, 0.50),
}

THINK = re.compile(r"<think>.*?</think>", re.S)


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    usd: float = 0.0
    calls: int = 0


@dataclass
class LLM:
    base_url: str
    api_key: str
    model: str
    provider: str = "venice"
    timeout: float = 180.0
    usage: Usage = field(default_factory=Usage)

    @classmethod
    def from_env(cls, model: str | None = None) -> "LLM":
        provider = os.environ.get("HS_LLM_PROVIDER", "venice")
        if provider == "vast":
            return cls(os.environ["HS_VAST_LLM_URL"].rstrip("/"), os.environ.get("HS_VAST_LLM_KEY", ""),
                       model or os.environ.get("HS_VAST_LLM_MODEL", "inkling-2-mini"), provider="vast")
        return cls("https://api.venice.ai/api/v1", os.environ["VENICE_API_KEY"],
                   model or os.environ.get("HS_LLM_MODEL", "inkling-2-mini"), provider="venice")

    def _body(self, messages: list[dict[str, str]], temperature: float, max_tokens: int,
              schema: dict[str, Any] | None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": temperature,
                                "max_tokens": max_tokens}
        if schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "turn", "strict": False, "schema": schema}}
        if self.provider == "venice":
            body["venice_parameters"] = {"include_venice_system_prompt": False}
        else:
            # our own server: keep the model's thinking short so one GPU can serve the whole faculty
            body["chat_template_kwargs"] = {"reasoning_effort": os.environ.get("HS_REASONING_EFFORT", "low")}
        return body

    async def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.3, max_tokens: int = 16000,
                   schema: dict[str, Any] | None = None, http: httpx.AsyncClient | None = None) -> str:
        own = http is None
        http = http or httpx.AsyncClient(timeout=self.timeout)
        try:
            body = self._body(messages, temperature, max_tokens, schema)
            for attempt in range(4):
                try:
                    r = await http.post(f"{self.base_url}/chat/completions", json=body,
                                        headers={"Authorization": f"Bearer {self.api_key}"})
                except httpx.TransportError:
                    if attempt == 3:
                        raise
                    await asyncio.sleep(2 ** attempt)
                    continue
                if r.status_code == 400 and "response_format" in body:
                    body.pop("response_format")  # endpoint without structured output: fall back to prompt-only JSON
                    continue
                if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                    await asyncio.sleep(2 ** attempt)
                    continue
                if r.status_code >= 400:
                    raise LLMError(f"{self.provider} HTTP {r.status_code}: {r.text[:300]}")
                data = r.json()
                self._account(data.get("usage") or {})
                choice = data["choices"][0]
                text = THINK.sub("", choice["message"].get("content") or "").strip()
                if not text and choice.get("finish_reason") == "length" and body["max_tokens"] < 32000:
                    body["max_tokens"] = 32000  # a reasoning model spent its whole budget thinking
                    continue
                return text
            raise LLMError(f"{self.provider}: gave up after retries")
        finally:
            if own:
                await http.aclose()

    def _account(self, usage: dict[str, Any]) -> None:
        p, c = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        pin, pout = PRICES.get(self.model, (0.0, 0.0)) if self.provider == "venice" else (0.0, 0.0)
        self.usage.prompt_tokens += p
        self.usage.completion_tokens += c
        self.usage.usd += (p * pin + c * pout) / 1e6
        self.usage.calls += 1

    async def json(self, messages: list[dict[str, str]], schema: dict[str, Any], **kw: Any) -> dict[str, Any]:
        text = await self.chat(messages, schema=schema, **kw)
        return parse_json(text)


def parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        val = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise
        val = json.loads(text[start : end + 1])
    if not isinstance(val, dict):
        raise ValueError("expected a JSON object")
    return val
