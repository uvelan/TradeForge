"""Allowlisted projection for local saved research, with no live MCP or order client."""

from collections.abc import Callable
from threading import Lock
from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Record, Scope, Snapshot, Stamp

READ = {
    "get_data_quality": {"covered", "missing", "lag_ms"},
    "scan_stocks": {"rank", "score_ppm"},
    "review_journal": {"resolved", "missed", "rejected"},
    "get_risk_report": {"locked", "headroom_minor"},
    "compare_models": {"paired", "delta_ppm"},
    "get_fundamentals": {"period", "sales_minor", "earnings_minor"},
    "get_market_data": {"bid", "ask", "volume", "close"},
    "analyze_news": {"origins", "conflicts", "material", "omissions"},
    "evaluate_strategy": {"population", "cost_minor", "net_minor"},
}
PREVIEW = {
    "run_backtest": {"sessions", "cost_minor", "net_minor"},
    "simulate_order": {"units", "cost_minor", "fill_minor"},
}
RESOLVED = frozenset(("review_journal", "get_risk_report", "compare_models", "evaluate_strategy"))


class Request(Record):
    snapshot: Snapshot
    tool: ID
    subject: ID
    purpose: Literal["research", "sandbox"]
    reference: ID


class Cell(Record):
    name: ID
    value: int = Field(ge=-(2**53 - 1), le=2**53 - 1)
    scope: Scope
    available_ms: Stamp
    source: ID


class Projection(Record):
    request: Request
    fields: tuple[Cell, ...] = Field(min_length=1, max_length=12)
    expires_ms: Stamp
    resolved_ms: Stamp | None = None
    dataset: Literal["development", "historical", "synthetic"]
    access: Literal["model", "display"]


class Unavailable(Exception):
    """Never include request content or provider text in errors."""


class Catalogue:
    """Bounded per-investigation lookup on a preprojected saved tape. No arbitrary RPC."""

    venues: frozenset[str]
    tools: dict[str, set[str]]
    resolved: frozenset[str]

    def __init__(
        self,
        snapshot: Snapshot,
        allowed: tuple[Request, ...],
        tape: tuple[Projection, ...],
        current: Callable[[Request], bool],
        clock: Callable[[], int],
        *,
        budget: int = 4,
    ):
        self._snapshot = Snapshot.model_validate(snapshot)
        if (
            self._snapshot.scope.venue not in self.venues
            or type(budget) != int
            or not 1 <= budget <= 8
            or len(allowed) > 128
            or len(tape) > 128
        ):
            raise ValueError("Invalid budget or profile")
        self._allowed = frozenset(Request.model_validate(r) for r in allowed)
        self._tape = {p.request: p for p in map(Projection.model_validate, tape)}
        if len(self._tape) != len(tape):
            raise ValueError("Ambiguous tape")
        self._current, self._clock, self._left = current, clock, budget
        self._lock = Lock()
        self._last = 0

    def check(self, request):
        s = self._snapshot
        now = self._clock()
        if type(now) != int or not self._last <= now < s.expires_ms or s.scope.cutoff_ms > now:
            raise Unavailable()
        self._last = now
        if (
            request.snapshot != s
            or request.subject != s.scope.subject
            or request not in self._allowed
            or request.tool not in self.tools
            or (request.tool in PREVIEW) != (request.purpose == "sandbox")
            or self._current(request) is not True
        ):
            raise Unavailable()
        end = self._clock()
        if type(end) != int or not now <= end < s.expires_ms:
            raise Unavailable()
        self._last = end
        return end

    def read(self, request: Request) -> Projection:
        with self._lock:
            try:
                request = Request.model_validate(request)
                if not self._left:
                    raise Unavailable()
                self._left -= 1
                self.check(request)
                row = self._tape[request]
                return self._verify(request, row)
            except Exception:
                raise Unavailable() from None

    def _verify(self, request, row):
        row = Projection.model_validate(row)
        scope = self._snapshot.scope
        names = {c.name for c in row.fields}
        if (
            row.request != request
            or row.access != "model"
            or len(names) != len(row.fields)
            or not names <= self.tools[request.tool]
            or any(c.scope != scope or c.available_ms > scope.cutoff_ms for c in row.fields)
            or ((row.resolved_ms is None) != (request.tool not in self.resolved))
            or row.resolved_ms is not None
            and row.resolved_ms > scope.cutoff_ms
            or request.purpose == "sandbox"
            and row.dataset != "synthetic"
            or self.check(request) >= row.expires_ms
        ):
            raise Unavailable()
        return row
