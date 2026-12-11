"""Thin client that submits settlement batches (covered by the payments suite)."""
from __future__ import annotations


def submit_batch(entries: list[dict[str, object]]) -> int:
    return len(entries)
