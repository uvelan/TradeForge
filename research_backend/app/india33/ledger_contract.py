"""Isolated fixture contracts. No operational account or routing option exists."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

START = 100_000
SCHEMA = "india33.offline.ledger.1"


class Denied(ValueError):
    """Command refused before execution."""


def check(condition, message):
    if not condition:
        raise Denied(message)


def amount(value, minimum=0):
    check(type(value) is int and minimum <= value <= 10**15, "invalid integer or amount")
    return value


def day(ms):
    return (datetime.fromtimestamp(amount(ms) // 1000, UTC) + timedelta(minutes=330)).date().isoformat()


@dataclass(frozen=True)
class Policy:
    trial: str = "synthetic"
    owner: str = "offline"
    account: str = "disposable-INR"
    currency: str = "INR"
    mode: str = "fixture"
    revision: str = SCHEMA
    fee_table: str = "frozen-paise-1"
    sessions: str = "fixture-IST-1"
    clearing: str = "fixture-clearing-1"
    loss_period: str = "replay"
    opening: int = START
    lot_size: int = 1
    slots: int = 1
    issuer_cap: int = START
    sector_cap: int = START
    gap_cap: int = START
    aggregate_cap: int = START
    loss_cap: int = START
    drawdown_cap: int = START
    valid_until: int = 4_102_444_800_000

    def __post_init__(self):
        for key, value in vars(self).items():
            if key.endswith("_cap"):
                check(amount(value, 1) <= START, "capacity increase")
            elif key == "valid_until":
                amount(value, 1)
            elif key in {"trial", "owner", "fee_table", "sessions", "clearing"}:
                check(isinstance(value, str) and 0 < len(value.strip()) <= 100, "missing fixture policy")
            else:
                default = self.__dataclass_fields__[key].default
                check(type(default) is type(value) and value == default, "unsupported mandate")
