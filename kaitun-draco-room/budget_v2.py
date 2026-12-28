"""Compatibility facade.

The project has one canonical budget database/schema: budget.py.
This module deliberately creates no tables, preventing schema collisions
with older budget_v2 installations.
"""
from __future__ import annotations

from typing import Any
import budget as _budget

TOTAL_BUDGET_VND = 100_000
SAFETY_RESERVE_VND = 15_000
INTERNAL_LIMIT_VND = TOTAL_BUDGET_VND - SAFETY_RESERVE_VND
DEFAULT_USD_TO_VND = 30_000

def initialize() -> None:
    _budget.initialize()
    current = _budget.get_limit()
    if current > INTERNAL_LIMIT_VND:
        _budget.set_limit(INTERNAL_LIMIT_VND)

def configure_price(
    provider: str,
    model: str,
    input_usd_per_million: float,
    output_usd_per_million: float,
    usd_to_vnd: float = DEFAULT_USD_TO_VND,
) -> None:
    _budget.configure_price(
        provider, model, input_usd_per_million,
        output_usd_per_million, usd_to_vnd
    )

def calculate_cost(
    provider: str, model: str, input_tokens: int, output_tokens: int
) -> float:
    return _budget.calculate_cost(provider, model, input_tokens, output_tokens)

def reserve_call(
    provider: str, model: str, input_tokens: int, max_output_tokens: int
) -> dict[str, Any]:
    reservation_id = _budget.reserve_call(
        provider, model, input_tokens, max_output_tokens
    )
    return {
        "reservation_id": reservation_id,
        "provider": provider.lower(),
        "model": model,
        "month": _budget.current_month(),
    }

def mark_submitted(reservation_id: str) -> None:
    _budget.mark_submitted(reservation_id)

def mark_unknown(reservation_id: str) -> None:
    _budget.mark_unknown(reservation_id)

def settle_call(
    reservation_id: str, actual_input_tokens: int, actual_output_tokens: int
) -> dict[str, Any]:
    cost = _budget.settle_call(
        reservation_id, actual_input_tokens, actual_output_tokens
    )
    return {"actual_cost_vnd": cost}

def cancel_reservation(reservation_id: str) -> bool:
    return _budget.cancel_reservation(reservation_id)

def get_status() -> dict[str, Any]:
    value = _budget.get_status()
    return {
        "month": value["month"],
        "total_limit_vnd": TOTAL_BUDGET_VND,
        "internal_limit_vnd": value["limit_vnd"],
        "safety_reserve_vnd": TOTAL_BUDGET_VND - value["limit_vnd"],
        "spent_vnd": value["spent_vnd"],
        "reserved_vnd": value["reserved_vnd"],
        "committed_vnd": value["spent_vnd"] + value["reserved_vnd"],
        "remaining_internal_vnd": value["remaining_vnd"],
        "unknown_reservations": value["unknown_reservations"],
    }

def set_limit(
    total_limit_vnd: float,
    safety_reserve_vnd: float = SAFETY_RESERVE_VND,
) -> None:
    total = int(total_limit_vnd)
    reserve = int(safety_reserve_vnd)
    if total < 1 or total > TOTAL_BUDGET_VND:
        raise ValueError("Tổng ngân sách phải từ 1đ đến 100.000đ.")
    if reserve < 0 or reserve >= total:
        raise ValueError("Mức dự phòng không hợp lệ.")
    _budget.set_limit(min(INTERNAL_LIMIT_VND, total - reserve))

initialize()

if __name__ == "__main__":
    import json
    print(json.dumps(get_status(), ensure_ascii=False, indent=2))
