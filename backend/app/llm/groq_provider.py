import asyncio
import hashlib
import json
from abc import ABC, abstractmethod
from collections import OrderedDict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from math import isfinite
from time import monotonic
from typing import Dict, List, Optional

import httpx
from app.core.config import settings
from pydantic import BaseModel


class LLMResponse(BaseModel):
    content: str
    model_name: str
    provider: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    latency_ms: float


class BaseLLMProvider(ABC):
    @abstractmethod
    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 512,
        reasoning_effort: str | None = None,
    ) -> LLMResponse:
        pass


class GroqProvider(BaseLLMProvider):
    def __init__(self, api_key: str, model_name: Optional[str] = None):
        self.api_key = api_key
        self.model_name = model_name or settings.GROQ_MODEL
        self.rate_limited_until: dict[str, float] = {}
        self._responses: OrderedDict[str, tuple[float, LLMResponse]] = OrderedDict()
        self.fallback_models = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
        self.base_url = "https://api.groq.com/openai/v1/chat/completions"

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 512,
        reasoning_effort: str | None = None,
    ) -> LLMResponse:
        if not self.api_key or self.api_key.startswith("gsk_placeholder"):
            raise ValueError(
                "Real GROQ_API_KEY is missing in backend/.env. Please configure your actual Groq API key."
            )

        cache_key = hashlib.sha256(
            json.dumps(
                [messages, temperature, max_tokens, reasoning_effort], sort_keys=True
            ).encode()
        ).hexdigest()
        cached = self._responses.get(cache_key)
        if cached and cached[0] > monotonic():
            self._responses.move_to_end(cache_key)
            return cached[1]

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        # Try primary model first, followed by fallbacks if transient failure/timeout
        candidate_models = [self.model_name] + [
            m for m in self.fallback_models if m != self.model_name
        ]
        next_slot = min(
            self.rate_limited_until.get(model, 0) for model in candidate_models
        )
        delay = next_slot - monotonic()
        if 0 < delay <= 2:
            await asyncio.sleep(delay)
        last_error = None

        for model in candidate_models:
            if self.rate_limited_until.get(model, 0) > monotonic():
                last_error = f"Groq {model} is cooling down after HTTP 429"
                continue
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            }
            if reasoning_effort and model in {
                "openai/gpt-oss-20b",
                "openai/gpt-oss-120b",
            }:
                payload["reasoning_effort"] = reasoning_effort
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    response = await client.post(
                        self.base_url, headers=headers, json=payload
                    )
                    if response.status_code == 200:
                        data = response.json()
                        choice = data["choices"][0]
                        content = choice["message"]["content"]
                        if not content or choice.get("finish_reason") == "length":
                            last_error = f"Groq {model} returned an incomplete response"
                            continue
                        usage = data.get("usage", {})
                        result = LLMResponse(
                            content=content,
                            model_name=model,
                            provider="groq",
                            prompt_tokens=usage.get("prompt_tokens"),
                            completion_tokens=usage.get("completion_tokens"),
                            latency_ms=0.0,
                        )
                        self._responses[cache_key] = (monotonic() + 300, result)
                        self._responses.move_to_end(cache_key)
                        if len(self._responses) > 256:
                            self._responses.popitem(last=False)
                        return result
                    if response.status_code == 429:
                        delay = retry_delay(response.headers.get("Retry-After", ""))
                        self.rate_limited_until[model] = max(
                            self.rate_limited_until.get(model, 0), monotonic() + delay
                        )
                    last_error = f"Groq {model} returned HTTP {response.status_code}"
            except Exception as e:
                err_text = str(e).strip() or type(e).__name__
                last_error = f"Groq {model} request failed: {err_text}"

        raise RuntimeError(
            last_error or "All Groq model endpoints timed out or failed."
        )


def retry_delay(header):
    try:
        delay = float(header)
    except ValueError:
        try:
            stamp = parsedate_to_datetime(header)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            delay = (stamp - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return 10.0
    return max(1.0, delay) if isfinite(delay) else 10.0


@lru_cache(maxsize=1)
def get_llm_provider() -> BaseLLMProvider:
    if settings.LLM_PROVIDER.lower() == "groq":
        return GroqProvider(
            api_key=settings.GROQ_API_KEY, model_name=settings.GROQ_MODEL
        )
    raise NotImplementedError(
        f"Provider {settings.LLM_PROVIDER} not supported in current MVP."
    )
