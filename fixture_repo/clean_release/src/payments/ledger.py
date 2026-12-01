"""Settlement ledger entry validation with bounded retries."""
from __future__ import annotations

MAX_RETRIES = 3


def verify_balance(credits_cents: int, debits_cents: int) -> bool:
    return credits_cents == debits_cents


def post_settlement(entry_id: str, credits_cents: int, debits_cents: int) -> dict[str, object]:
    if not verify_balance(credits_cents, debits_cents):
        raise ValueError(f"unbalanced settlement {entry_id}")
    return {"entry_id": entry_id, "amount_cents": credits_cents, "max_retries": MAX_RETRIES}
