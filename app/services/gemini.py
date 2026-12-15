"""Shared Gemini transport for mentor responses and catalog translation."""
import logging
from collections.abc import Callable

import httpx

logger = logging.getLogger(__name__)

MENTOR_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
TRANSLATION_MODELS = MENTOR_MODELS[::-1]


async def generate_text(api_key: str, payload: dict, *, models: tuple[str, str],
                        process: Callable[[str], str] | None = None) -> str:
    async with httpx.AsyncClient(timeout=30.0, headers={"x-goog-api-key": api_key}) as client:
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                candidate = response.json()["candidates"][0]
                if not isinstance(candidate, dict) or candidate.get("finishReason") != "STOP":
                    raise ValueError("Incomplete response")
                text = "".join(part.get("text", "") for part in candidate["content"]["parts"]
                               if isinstance(part, dict) and not part.get("thought")).strip()
                if not text:
                    raise ValueError("Empty response")
                return process(text) if process else text
            except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
                if model == models[-1]:
                    if isinstance(exc, httpx.HTTPError):
                        raise
                    raise ValueError("Invalid Gemini response") from exc
                logger.warning("Gemini model %s failed (%s), trying fallback", model, type(exc).__name__)
