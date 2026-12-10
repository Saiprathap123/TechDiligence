"""Keep secrets out of traces. Applied to everything sent to Langfuse as input, output or metadata.

It is a net, not a promise: it catches the credential shapes this project handles (provider keys,
Langfuse keys, AWS key ids, JWTs, bearer tokens). Traces must still never be fed anything that is
secret by position rather than by shape.
"""

import re
from typing import Any

REDACTED = "[REDACTED]"
PATTERNS = [
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),  # AWS access key id
    re.compile(r"\b(?:sk|pk)-lf-[A-Za-z0-9-]{8,}\b"),  # Langfuse keys
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"),  # Groq
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b"),  # Anthropic and OpenAI style
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),  # a JWT
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(
        r"(?i)\b(aws_secret_access_key|aws_session_token|api[_-]?key|secret|password)"
        r"(\s*[=:]\s*)[\"']?[^\s\"',;]{8,}"
    ),
]


def redact(value: Any) -> Any:
    """The same structure with secret-shaped text replaced. Never raises."""
    try:
        if isinstance(value, str):
            text = value
            for pattern in PATTERNS[:-1]:
                text = pattern.sub(REDACTED, text)
            return PATTERNS[-1].sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
        if isinstance(value, dict):
            return {key: redact(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [redact(item) for item in value]
        return value
    except Exception:
        return REDACTED


def mask(*, data: Any, **_: Any) -> Any:
    """The hook Langfuse calls on every input, output and metadata value."""
    return redact(data)
