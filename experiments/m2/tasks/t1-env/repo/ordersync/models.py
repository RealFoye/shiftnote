from dataclasses import dataclass


@dataclass(frozen=True)
class Order:
    order_id: str
    customer: str
    amount_cents: int


@dataclass(frozen=True)
class Refund:
    order_id: str
    amount_cents: int
    reason: str
