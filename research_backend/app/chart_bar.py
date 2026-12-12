"""Shared numeric contract for plotted candles and saved replay evidence."""
from pydantic import BaseModel, ConfigDict, FiniteFloat, ValidatorFunctionWrapHandler, field_validator


class ChartBar(BaseModel):
    model_config = ConfigDict(strict=True)

    time: int
    open: FiniteFloat
    high: FiniteFloat
    low: FiniteFloat
    close: FiniteFloat

    @field_validator("open", "high", "low", "close", mode="wrap")
    @classmethod
    def exact_price(cls, value: object, handler: ValidatorFunctionWrapHandler) -> float:
        # Strict floats still admit integers. Reject a lossy conversion before
        # a submitted or archived price can compare equal to a different value.
        price = handler(value)
        if price != value:
            raise ValueError("Chart price loses precision")
        return price


def archived_chart_bar(row: dict) -> ChartBar:
    """Check without rewriting the source row, its metadata or its numeric encoding."""
    try:
        return ChartBar.model_validate(row)
    except ValueError as exc:
        raise ValueError("Invalid archived chart values") from exc
