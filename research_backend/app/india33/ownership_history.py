"""Independent synthetic history for disposed securities and dated external flows."""

import sqlite3
import tempfile
from dataclasses import dataclass
from math import isfinite, prod
from pathlib import Path


def _check(ok):
    if not ok:
        raise ValueError("Invalid Ownership history")


def _positive(*values):
    return all(type(x) is int and x > 0 for x in values)


class History:
    """Paise ledger. Position intervals are half-open, payments are already in cash.

    The event amounts are signed *per entitled unit*. For non-cash actions supply
    verified successor position intervals separately. An unreconciled share event
    suspends valuation. No settlement or award inferred from a market price.
    """

    def __init__(self, path):
        path = Path(path).absolute()
        _check(
            path.is_relative_to(Path(tempfile.gettempdir()).resolve())
            and path.resolve() == path
            and path.name.endswith(".india33.sqlite")
            and (not path.exists() or path.stat().st_nlink == 1)
        )
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            _check(not tables or tables == {"positions", "actions", "payments"})
            self.db.execute("""CREATE TABLE IF NOT EXISTS positions(
                lot TEXT PRIMARY KEY,issuer TEXT,security TEXT,alias TEXT,first INTEGER,last INTEGER,units INTEGER)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS actions(
                event TEXT,revision INTEGER,security TEXT,day INTEGER,kind TEXT,amount INTEGER,at INTEGER,
                reconciled INTEGER,PRIMARY KEY(event,revision))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS payments(
                receipt TEXT PRIMARY KEY,event TEXT,amount INTEGER,at INTEGER)""")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def position(self, lot, issuer, security, alias, first, last, units):
        _check(
            lot
            and issuer
            and security
            and alias
            and _positive(first, units)
            and (last is None or (_positive(last) and last > first))
        )
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            values = (lot, issuer, security, alias, first, last, units)
            previous = self.db.execute("SELECT * FROM positions WHERE lot=?", (lot,)).fetchone()
            if previous:
                _check(tuple(previous) == values)
                return
            _check(
                not self.db.execute(
                    "SELECT 1 FROM positions WHERE security=? AND issuer<>?", (security, issuer)
                ).fetchone()
            )
            _check(
                not self.db.execute(
                    "SELECT 1 FROM actions WHERE security=? AND day>=? AND (? IS NULL OR day<?)",
                    (security, first, last, last),
                ).fetchone()
            )
            self.db.execute("INSERT INTO positions VALUES(?,?,?,?,?,?,?)", values)

    def action(self, event, security, record, kind, revision, per_unit, at, *, reconciled=False):
        _check(event and security and _positive(record, revision, at) and record <= at and type(per_unit) is int)
        _check(kind in {"dividend", "split", "rights", "delisting"})
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            qty = self.db.execute(
                """SELECT SUM(units) FROM positions
                WHERE security=? AND first<=? AND (last IS NULL OR last>?)""",
                (security, record, record),
            ).fetchone()[0]
            _check(qty and (not per_unit or abs(per_unit) * qty < 2**63))
            values = (
                event,
                revision,
                security,
                record,
                kind,
                per_unit * qty,
                at,
                int(kind == "dividend" or reconciled),
            )
            old = self.db.execute("SELECT * FROM actions WHERE event=? ORDER BY revision DESC", (event,)).fetchone()
            if old and revision <= old["revision"]:
                previous = self.db.execute(
                    "SELECT * FROM actions WHERE event=? AND revision=?", (event, revision)
                ).fetchone()
                _check(previous and tuple(previous) == values)
                return 0
            if old:
                _check(
                    (old["security"], old["day"], old["kind"]) == (security, record, kind)
                    and at >= old["at"]
                    and revision == old["revision"] + 1
                )
            else:
                _check(revision == 1)
            self.db.execute("INSERT INTO actions VALUES(?,?,?,?,?,?,?,?)", values)
            return values[5] - (old["amount"] if old else 0)

    def payment(self, receipt, event, amount, at):
        _check(receipt and event and _positive(at) and type(amount) is int and amount != 0)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            values = (receipt, event, amount, at)
            previous = self.db.execute("SELECT * FROM payments WHERE receipt=?", (receipt,)).fetchone()
            if previous:
                _check(tuple(previous) == values)
                return
            action = self.db.execute("SELECT * FROM actions WHERE event=? ORDER BY revision DESC", (event,)).fetchone()
            _check(action and action["at"] <= at)
            paid, latest = self.db.execute(
                "SELECT SUM(amount),MAX(at) FROM payments WHERE event=?", (event,)
            ).fetchone()
            due = action["amount"] - (paid or 0)
            _check((latest or 0) <= at and amount * due > 0 and abs(amount) <= abs(due))
            self.db.execute("INSERT INTO payments VALUES(?,?,?,?)", values)

    def reconcile(self, at, cash, marks):
        _check(_positive(at) and type(cash) is int)
        with self.db:
            self.db.execute("BEGIN")
            claims, positions = {}, {}
            rows = list(self.db.execute("SELECT * FROM positions WHERE first<=?", (at,)))
            for row in rows:
                if row["last"] is None or row["last"] > at:
                    key = row["security"]
                    positions[key] = positions.get(key, 0) + row["units"]
            _check(all(key in marks and _positive(marks[key]) for key in positions))
            marked = sum(marks[key] * qty for key, qty in positions.items())
            for event in self.db.execute("SELECT * FROM actions WHERE at<=? ORDER BY revision", (at,)):
                claims[event["event"]] = event
            _check(all(event["reconciled"] for event in claims.values()))
            due = {key: row["amount"] for key, row in claims.items()}
            for payment in self.db.execute("SELECT * FROM payments WHERE at<=?", (at,)):
                due[payment["event"]] -= payment["amount"]
            receivables = sum(max(v, 0) for v in due.values())
            liabilities = sum(max(-v, 0) for v in due.values())
            return dict(
                history=len(rows),
                positions=positions,
                claims=due,
                receivables=receivables,
                liabilities=liabilities,
                marked=marked,
                nav=cash + marked + receivables - liabilities,
            )


@dataclass(frozen=True)
class Mark:
    """Single aligned close. Both hypothetical NAVs are after fees and identical end flows."""

    day: int
    nav: int
    flow: int
    fee: int
    cash: int
    index: float | None
    equal_nav: int
    equal_fee: int
    verified: bool = True
    benchmark: str = "broad-INR-total-return"
    invested: bool = False


def compare(marks):
    """Chain net returns with external flow neutralization. Index already contains distributions."""
    if len(marks) < 2:
        return None
    start = marks[0]
    if start.flow or start.nav != start.equal_nav:
        return None
    for m in marks:
        if (
            m.verified is not True
            or type(m.invested) is not bool
            or m.benchmark != "broad-INR-total-return"
            or not _positive(m.day, m.nav, m.equal_nav)
            or not all(type(x) is int for x in (m.flow, m.fee, m.cash, m.equal_fee))
            or min(m.cash, m.fee, m.equal_fee) < 0
            or type(m.index) not in (int, float)
            or not isfinite(m.index)
            or m.index <= 0
        ):
            return None
    net, gross, equal, cash_drag, excess = [], [], [], [], []
    wealth = peak = 1
    drawdown = 0
    for a, b in zip(marks[:-1], marks[1:], strict=True):
        if b.day <= a.day or min(b.nav, b.equal_nav) <= b.flow:
            return None
        net.append((b.nav - b.flow) / a.nav)
        gross.append((b.nav - b.flow + b.fee) / a.nav)
        equal.append((b.equal_nav - b.flow) / a.equal_nav)
        change = b.index / a.index - 1
        cash_drag.append(a.cash / a.nav * change)
        excess.append(net[-1] - 1 - change)
        wealth *= net[-1]
        peak = max(peak, wealth)
        drawdown = max(drawdown, 1 - wealth / peak)
    benchmark = marks[-1].index / start.index - 1
    return dict(
        net=wealth - 1,
        gross=prod(gross) - 1,
        equal_weight=prod(equal) - 1,
        benchmark=benchmark,
        excess=wealth - 1 - benchmark,
        max_drawdown=drawdown,
        period_excess=excess,
        fees=sum(m.fee for m in marks[1:]),
        equal_fees=sum(m.equal_fee for m in marks[1:]),
        cash_drag=sum(cash_drag),
        investable=all(m.invested for m in marks),
        enabled=False,
    )
