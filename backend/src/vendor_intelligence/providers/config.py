"""Pick the model provider from configuration."""

from __future__ import annotations

import os

from vendor_intelligence.providers.base import ChatProvider
from vendor_intelligence.providers.groq import GroqProvider


def configured_provider() -> ChatProvider:
    """Select the provider and model from configuration; changing either needs no code."""
    provider = os.environ.get("MODEL_PROVIDER", "groq").casefold()
    if provider == "groq":
        key = os.environ.get("GROQ_API_KEY", "")
        model = os.environ.get("GROQ_CHAT_MODEL", "openai/gpt-oss-120b")
        if not key or not model:
            raise ValueError("Chat provider is not configured")
        return GroqProvider(key, model)
    if provider == "bedrock":
        # Credentials come from the standard AWS chain (environment, profile, SSO).
        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION", "")
        if not region:
            raise ValueError("Chat provider is not configured")
        from vendor_intelligence.providers.bedrock import BedrockProvider

        return BedrockProvider(
            os.environ.get("BEDROCK_MODEL_ID", "global.anthropic.claude-sonnet-5-5"),
            region,
            os.environ.get("BEDROCK_EFFORT", "medium"),
        )
    raise ValueError("Chat provider is not configured")
