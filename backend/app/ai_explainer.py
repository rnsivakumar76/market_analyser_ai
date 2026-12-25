"""
AI Explainer Service — adapter for LLM-based signal explanations.

This module:
- Calls LLM APIs (OpenAI, Gemini, etc.)
- Handles API errors and retries
- Maps domain prompts to API requests
"""

import logging
import os
from typing import Optional
from httpx import AsyncClient, TimeoutException

from domain.ai.explanation import (
    build_explanation_prompt,
    parse_ai_explanation,
    SignalContext,
    AIExplanation,
    should_request_ai_explanation,
)

logger = logging.getLogger(__name__)


class AIExplainer:
    """AI explanation service with support for multiple LLM providers."""

    def __init__(self):
        self.provider = os.environ.get("AI_PROVIDER", "openai").lower()
        self.api_key = os.environ.get("AI_API_KEY", "")
        self.model = os.environ.get("AI_MODEL", "gpt-4o-mini")
        self.client = AsyncClient(timeout=30.0)

    async def explain_signal(self, context: SignalContext) -> Optional[AIExplanation]:
        """
        Generate AI explanation for a trading signal.

        Args:
            context: SignalContext with market and policy information

        Returns:
            AIExplanation or None if API call fails
        """
        if not self.api_key:
            logger.warning("AI_API_KEY not set, skipping AI explanation")
            return None

        if not should_request_ai_explanation(context):
            logger.info("AI explanation not warranted for this signal")
            return None

        prompt = build_explanation_prompt(context)

        try:
            if self.provider == "openai":
                return await self._call_openai(prompt)
            elif self.provider == "gemini":
                return await self._call_gemini(prompt)
            else:
                logger.error(f"Unsupported AI provider: {self.provider}")
                return None
        except Exception as e:
            logger.error(f"AI explanation failed: {e}")
            return None

    async def _call_openai(self, prompt: str) -> Optional[AIExplanation]:
        """Call OpenAI API for explanation."""
        url = "https://api.openai.com/v1/chat/completions"

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a trading decision assistant. Provide clear, risk-aware explanations of trading signals without making financial guarantees."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "temperature": 0.3,  # Lower temperature for more consistent responses
            "max_tokens": 500,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            response = await self.client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

            content = data["choices"][0]["message"]["content"]
            return parse_ai_explanation(content)
        except TimeoutException:
            logger.error("OpenAI API timeout")
            return None
        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
            return None

    async def _call_gemini(self, prompt: str) -> Optional[AIExplanation]:
        """Call Google Gemini API for explanation."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"

        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": "You are a trading decision assistant. Provide clear, risk-aware explanations of trading signals without making financial guarantees.\n\n" + prompt
                        }
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": 500,
            }
        }

        try:
            response = await self.client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()

            content = data["candidates"][0]["content"]["parts"][0]["text"]
            return parse_ai_explanation(content)
        except TimeoutException:
            logger.error("Gemini API timeout")
            return None
        except Exception as e:
            logger.error(f"Gemini API error: {e}")
            return None


# Singleton instance
_ai_explainer: Optional[AIExplainer] = None


def get_ai_explainer() -> AIExplainer:
    """Get or create the AI explainer singleton."""
    global _ai_explainer
    if _ai_explainer is None:
        _ai_explainer = AIExplainer()
    return _ai_explainer
