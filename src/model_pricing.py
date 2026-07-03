"""Register pricing for custom models that litellm does not know about.

OpenHands derives ``accumulated_cost`` from litellm's cost map. Self-hosted /
gateway models such as ``moonshot/kimi-k2.7-code`` are absent from that map, so
their cost silently computes as ``$0`` (untracked). Registering an explicit
price entry — including the cache-read rate — makes cost tracking work.
"""

import logging
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

__all__ = [
    "ModelPrice",
    "build_cost_entry",
    "CUSTOM_MODEL_PRICES",
    "register_custom_model_pricing",
]

_PER_MILLION = 1_000_000


@dataclass(frozen=True)
class ModelPrice:
    """Per-million-token pricing for one model (USD)."""

    input_per_million: float            # cache-miss input price
    cache_hit_input_per_million: float  # cached (prompt-cache read) input price
    output_per_million: float
    context_window: int
    provider: str


def build_cost_entry(price: ModelPrice) -> Dict[str, object]:
    """Convert a :class:`ModelPrice` into a litellm ``model_cost`` entry."""
    return {
        "input_cost_per_token": price.input_per_million / _PER_MILLION,
        "cache_read_input_token_cost": price.cache_hit_input_per_million / _PER_MILLION,
        "output_cost_per_token": price.output_per_million / _PER_MILLION,
        "max_tokens": price.context_window,
        "max_input_tokens": price.context_window,
        "max_output_tokens": price.context_window,
        "litellm_provider": price.provider,
        "mode": "chat",
    }


# Prices from the provider's published table.
CUSTOM_MODEL_PRICES: Dict[str, ModelPrice] = {
    "moonshot/kimi-k2.7-code": ModelPrice(
        input_per_million=0.95,
        cache_hit_input_per_million=0.19,
        output_per_million=4.00,
        context_window=262_144,
        provider="moonshot",
    ),
}


def register_custom_model_pricing(
    prices: Optional[Dict[str, ModelPrice]] = None,
    register_fn: Optional[Callable[[Dict[str, object]], object]] = None,
) -> List[str]:
    """Register custom model prices with litellm so their cost is tracked.

    Idempotent and safe to call on every run. Returns the list of model ids
    registered; returns ``[]`` (with a warning) if litellm is unavailable.
    ``register_fn`` is injectable for testing.
    """
    prices = prices if prices is not None else CUSTOM_MODEL_PRICES

    if register_fn is None:
        try:
            import litellm
        except ImportError:
            logger.warning("litellm not importable; custom model pricing not registered")
            return []
        register_fn = litellm.register_model

    registered: List[str] = []
    for name, price in prices.items():
        entry = build_cost_entry(price)
        register_fn({name: entry})
        # Register the bare model name too: some call sites strip the provider/
        # prefix before litellm computes cost.
        bare = name.split("/", 1)[-1]
        if bare != name:
            register_fn({bare: entry})
        registered.append(name)
        logger.info(
            "Registered pricing for %s (in $%.2f/out $%.2f per 1M tokens)",
            name,
            price.input_per_million,
            price.output_per_million,
        )
    return registered
