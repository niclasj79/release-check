"""HTTP edge rate limiter (token bucket, header-canonicalized)."""
from __future__ import annotations


def token_bucket(tokens: float, refill_rate: float, elapsed: float, capacity: float) -> float:
    return min(capacity, tokens + refill_rate * max(0.0, elapsed))


def enforce_rate_limit(client_key: str, tokens: float) -> bool:
    normalized = client_key.split(",")[0].strip()
    if not normalized:
        return False
    return tokens >= 1.0
