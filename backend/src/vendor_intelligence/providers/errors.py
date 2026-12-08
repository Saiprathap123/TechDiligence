"""Provider-neutral error classes: agents and the API react to a kind of failure, not to
whichever vendor SDK raised it."""

import anthropic
import groq

QUOTA_ERRORS = (groq.RateLimitError, anthropic.RateLimitError)
BAD_REQUEST_ERRORS = (groq.BadRequestError, anthropic.BadRequestError)
TIMEOUT_ERRORS = (TimeoutError, groq.APITimeoutError, anthropic.APITimeoutError)
PROVIDER_ERRORS = (
    groq.APIStatusError,
    groq.APIConnectionError,
    anthropic.APIStatusError,
    anthropic.APIConnectionError,
)


class ModelRefusal(ValueError):
    """The model declined the request (safety classifier); never retried or hidden."""
