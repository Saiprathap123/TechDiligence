"""What a model call cost, from the tokens it used. Plain code, never a model's estimate.

Prices are US dollars per million tokens. Only prices that have been read from a published source
are built in; for any other model the cost is unknown (None), never guessed. Add or correct a price
without a code change through MODEL_PRICES_JSON, for example
    {"gpt-oss-120b": {"input": 0.15, "output": 0.60}}
The key is matched as a substring of the model id, so a Bedrock id such as
`global.anthropic.claude-sonnet-5-5` finds the `claude-sonnet-5-5` entry.

These are list prices. What an account is actually billed can differ (a cloud provider's own rate,
a regional premium, free-tier use); treat the figure as an estimate of list-price spend.
"""

import json
import os
from dataclasses import dataclass

# Claude Sonnet 5.5: Anthropic's pricing table (base input $2, output $10, cache hit $0.10, 5-minute
# cache write 1.25x base = $2.50 per million tokens), read from the Claude docs on 2026-12-10.
BUILT_IN: dict[str, dict[str, float]] = {
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_read": 0.10, "cache_write": 2.50},
}


@dataclass(frozen=True)
class Cost:
    """Dollars, split the way the tokens are billed."""

    input: float
    output: float
    cache_read: float
    cache_write: float

    @property
    def total(self) -> float:
        return self.input + self.output + self.cache_read + self.cache_write


def prices() -> dict[str, dict[str, float]]:
    """Built-in prices with any overrides from MODEL_PRICES_JSON applied on top."""
    found = dict(BUILT_IN)
    raw = os.environ.get("MODEL_PRICES_JSON", "")
    if raw:
        try:
            for key, value in json.loads(raw).items():
                found[str(key)] = {name: float(amount) for name, amount in value.items()}
        except (ValueError, AttributeError, TypeError):
            pass  # a malformed override must not break a request; built-in prices stay
    return found


def price_for(model: str) -> dict[str, float] | None:
    """The longest matching entry, so a specific override beats a general one."""
    table = prices()
    matches = [key for key in table if key.casefold() in model.casefold()]
    return table[max(matches, key=len)] if matches else None


def cost_of(model: str, usage: dict[str, int]) -> Cost | None:
    """Cost of one call. `input_tokens` is the uncached remainder (as the providers report it), so
    cached reads and writes are priced separately. None when the model's price is unknown."""
    price = price_for(model)
    if price is None:
        return None
    per_token = 1 / 1_000_000
    return Cost(
        input=usage.get("input_tokens", 0) * price.get("input", 0.0) * per_token,
        output=usage.get("output_tokens", 0) * price.get("output", 0.0) * per_token,
        cache_read=usage.get("cache_read_input_tokens", 0)
        * price.get("cache_read", price.get("input", 0.0))
        * per_token,
        cache_write=usage.get("cache_creation_input_tokens", 0)
        * price.get("cache_write", price.get("input", 0.0))
        * per_token,
    )
