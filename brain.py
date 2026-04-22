#!/usr/bin/env python3
"""Unified LLM brain — routes to Anthropic or Ollama based on BRAIN env var."""

import json
import os
from typing import AsyncGenerator, Tuple
import httpx

BRAIN = os.getenv("BRAIN", "anthropic")

_anthropic_client = None
_last_tokens: dict = {"input": 0, "output": 0}


def get_active() -> str:
    return BRAIN


def set_active(brain: str):
    global BRAIN
    BRAIN = brain


def reset_anthropic_client():
    """Call after updating ANTHROPIC_API_KEY at runtime."""
    global _anthropic_client
    _anthropic_client = None


def _get_anthropic():
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.AsyncAnthropic(
            api_key=os.environ.get("ANTHROPIC_API_KEY", "")
        )
    return _anthropic_client


def pop_last_tokens() -> Tuple[int, int]:
    """Returns (input, output) token counts from the last Anthropic call and resets them."""
    inp, out = _last_tokens["input"], _last_tokens["output"]
    _last_tokens["input"] = 0
    _last_tokens["output"] = 0
    return inp, out


# ── Public API ────────────────────────────────────────────────────────────────

async def chat_stream(system: str, messages: list, max_tokens: int = 1024) -> AsyncGenerator[str, None]:
    """Stream response text chunks. For Anthropic, also updates _last_tokens on completion."""
    if BRAIN == "ollama":
        async for chunk in _ollama_stream(system, messages, max_tokens):
            yield chunk
    else:
        async for chunk in _anthropic_stream(system, messages, max_tokens):
            yield chunk


async def chat(system: str, messages: list, max_tokens: int = 200) -> str:
    """Single-shot completion (non-streaming)."""
    if BRAIN == "ollama":
        return await _ollama_chat(system, messages, max_tokens)
    return await _anthropic_chat(system, messages, max_tokens)


async def vision(image_b64: str, prompt: str, max_tokens: int = 200) -> str:
    """Describe a PNG image from base64 data."""
    if BRAIN == "ollama":
        return await _ollama_vision(image_b64, prompt, max_tokens)
    return await _anthropic_vision(image_b64, prompt, max_tokens)


async def test_connection() -> dict:
    """Test the currently active brain. Returns {"status": "ok"|"error", "brain": ..., ...}"""
    if BRAIN == "ollama":
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(f"{_base()}/api/tags")
                models = [m["name"] for m in resp.json().get("models", [])]
                return {
                    "status": "ok",
                    "brain": "ollama",
                    "model": _model(),
                    "available_models": models,
                }
        except Exception as e:
            return {"status": "error", "brain": "ollama", "message": str(e)}
    else:
        try:
            client = _get_anthropic()
            await client.messages.create(
                model=os.getenv("ANTHROPIC_FAST_MODEL", "claude-haiku-4-5-20251001"),
                max_tokens=10,
                messages=[{"role": "user", "content": "ping"}],
            )
            return {
                "status": "ok",
                "brain": "anthropic",
                "model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
            }
        except Exception as e:
            return {"status": "error", "brain": "anthropic", "message": str(e)}


# ── Anthropic ─────────────────────────────────────────────────────────────────

async def _anthropic_stream(system: str, messages: list, max_tokens: int) -> AsyncGenerator[str, None]:
    global _last_tokens
    client = _get_anthropic()
    async with client.messages.stream(
        model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        max_tokens=max_tokens,
        system=system,
        messages=messages,
    ) as stream:
        async for chunk in stream.text_stream:
            yield chunk
        try:
            final = await stream.get_final_message()
            if hasattr(final, "usage"):
                _last_tokens["input"] = final.usage.input_tokens
                _last_tokens["output"] = final.usage.output_tokens
        except Exception:
            pass


async def _anthropic_chat(system: str, messages: list, max_tokens: int) -> str:
    client = _get_anthropic()
    msg = await client.messages.create(
        model=os.getenv("ANTHROPIC_FAST_MODEL", "claude-haiku-4-5-20251001"),
        max_tokens=max_tokens,
        system=system,
        messages=messages,
    )
    return msg.content[0].text


async def _anthropic_vision(image_b64: str, prompt: str, max_tokens: int) -> str:
    client = _get_anthropic()
    msg = await client.messages.create(
        model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        max_tokens=max_tokens,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image_b64}},
                {"type": "text", "text": prompt},
            ],
        }],
    )
    return msg.content[0].text


# ── Ollama ────────────────────────────────────────────────────────────────────

def _base() -> str:
    return os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")


def _model() -> str:
    return os.getenv("OLLAMA_MODEL", "llama3.2")


async def _ollama_stream(system: str, messages: list, max_tokens: int) -> AsyncGenerator[str, None]:
    payload = {
        "model": _model(),
        "messages": [{"role": "system", "content": system}] + messages,
        "stream": True,
        "options": {"num_predict": max_tokens},
    }
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", f"{_base()}/api/chat", json=payload) as resp:
            async for line in resp.aiter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    chunk = data.get("message", {}).get("content", "")
                    if chunk:
                        yield chunk
                except Exception:
                    pass


async def _ollama_chat(system: str, messages: list, max_tokens: int) -> str:
    payload = {
        "model": _model(),
        "messages": [{"role": "system", "content": system}] + messages,
        "stream": False,
        "options": {"num_predict": max_tokens},
    }
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(f"{_base()}/api/chat", json=payload)
        data = resp.json()
        return data.get("message", {}).get("content", "")


async def _ollama_vision(image_b64: str, prompt: str, max_tokens: int) -> str:
    model = os.getenv("OLLAMA_VISION_MODEL", _model())
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": prompt,
            "images": [image_b64],
        }],
        "stream": False,
        "options": {"num_predict": max_tokens},
    }
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(f"{_base()}/api/chat", json=payload)
        data = resp.json()
        return data.get("message", {}).get("content", "")
