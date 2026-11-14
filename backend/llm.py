from __future__ import annotations

import time
from typing import Any
import httpx
from pydantic import BaseModel

from .config import (
    OPENROUTER_API_KEY,
    OPENROUTER_BASE_URL,
    OPENROUTER_MAX_TOKENS,
    OPENROUTER_MODEL,
)


class LLMResult(BaseModel):
    content: str
    model: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int = 0
    cost_usd: float | None = None
    raw_response: dict[str, Any] | None = None


def call_llm(
    prompt: str | list[dict[str, str]],
    system_prompt: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    max_tokens: int | None = None,
    temperature: float = 0.2,
    json_mode: bool = False,
    timeout: float = 30.0,
) -> LLMResult:
    """Synchronous call to OpenRouter / OpenAI-compatible chat completions API."""
    key = api_key or OPENROUTER_API_KEY
    if not key:
        raise ValueError("OpenRouter API key is not configured. Please set openrouterAPIKey in .env")

    url = (base_url or OPENROUTER_BASE_URL).rstrip("/") + "/chat/completions"
    selected_model = model or OPENROUTER_MODEL
    limit_tokens = max_tokens if max_tokens is not None else OPENROUTER_MAX_TOKENS

    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    if isinstance(prompt, str):
        messages.append({"role": "user", "content": prompt})
    elif isinstance(prompt, list):
        messages.extend(prompt)

    payload: dict[str, Any] = {
        "model": selected_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": limit_tokens,
    }

    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://resilience-room.local",
        "X-Title": "Bolzano Resilience Room",
    }

    start_time = time.perf_counter()
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

    latency_ms = int((time.perf_counter() - start_time) * 1000)

    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError(f"OpenRouter returned empty choices: {data}")

    message_content = choices[0].get("message", {}).get("content", "")
    usage = data.get("usage", {})
    tokens_in = usage.get("prompt_tokens")
    tokens_out = usage.get("completion_tokens")
    cost_usd = usage.get("cost")
    actual_model = data.get("model", selected_model)

    return LLMResult(
        content=message_content,
        model=actual_model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        latency_ms=latency_ms,
        cost_usd=cost_usd,
        raw_response=data,
    )


async def call_llm_async(
    prompt: str | list[dict[str, str]],
    system_prompt: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    max_tokens: int | None = None,
    temperature: float = 0.2,
    json_mode: bool = False,
    timeout: float = 30.0,
) -> LLMResult:
    """Asynchronous call to OpenRouter / OpenAI-compatible chat completions API."""
    key = api_key or OPENROUTER_API_KEY
    if not key:
        raise ValueError("OpenRouter API key is not configured. Please set openrouterAPIKey in .env")

    url = (base_url or OPENROUTER_BASE_URL).rstrip("/") + "/chat/completions"
    selected_model = model or OPENROUTER_MODEL
    limit_tokens = max_tokens if max_tokens is not None else OPENROUTER_MAX_TOKENS

    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    if isinstance(prompt, str):
        messages.append({"role": "user", "content": prompt})
    elif isinstance(prompt, list):
        messages.extend(prompt)

    payload: dict[str, Any] = {
        "model": selected_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": limit_tokens,
    }

    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://resilience-room.local",
        "X-Title": "Bolzano Resilience Room",
    }

    start_time = time.perf_counter()
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

    latency_ms = int((time.perf_counter() - start_time) * 1000)

    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError(f"OpenRouter returned empty choices: {data}")

    message_content = choices[0].get("message", {}).get("content", "")
    usage = data.get("usage", {})
    tokens_in = usage.get("prompt_tokens")
    tokens_out = usage.get("completion_tokens")
    cost_usd = usage.get("cost")
    actual_model = data.get("model", selected_model)

    return LLMResult(
        content=message_content,
        model=actual_model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        latency_ms=latency_ms,
        cost_usd=cost_usd,
        raw_response=data,
    )
