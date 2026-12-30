from dataclasses import dataclass
from decimal import Decimal

MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Usage:
    """Token counts for one call. Input includes cached tokens; output excludes thinking tokens."""

    input: int = 0
    cached: int = 0
    output: int = 0
    thinking: int = 0


def cost_usd(usage: Usage, price: dict) -> Decimal:
    """Cost at paid prices. Gemini bills thinking tokens as output."""
    return (
        (usage.input - usage.cached) * price["input_usd"]
        + usage.cached * price["cached_usd"]
        + (usage.output + usage.thinking) * price["output_usd"]
    ) / MILLION
