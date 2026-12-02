"""End-of-day settlement reconciliation batch helper."""
from __future__ import annotations


def compute_net_delta(expected_cents: int, settled_cents: int) -> int:
    return settled_cents - expected_cents


def reconcile_batch(entries: list[tuple[int, int]]) -> dict[str, int]:
    deltas = [compute_net_delta(exp, actual) for exp, actual in entries]
    return {"count": len(entries), "net_delta_cents": sum(deltas)}
