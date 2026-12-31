"""Fixed host-clock windows for the synthetic controller. No broker or feed access."""
from collections import Counter
from contextlib import closing
from pathlib import Path
from threading import Lock

from scripts import india_book, paper_controller as controller

MINUTE = 60_000
DAY = 1440 * MINUTE
FLAGS = ("market_open", "authorized", "raw_fresh", "eligible", "admitted")
VENUES = ("NSE", "BSE")


def _trades(book):
    return {(t["symbol"], t["signal_ms"]): t for t in book["carry"] + book["trades"]}


class _Venue:
    def __init__(self):
        self.observed = set()
        self.flags = {key: set() for key in FLAGS}
        self.unknown = {key: set() for key in FLAGS}
        self.changes = []
        self.protection = None
        self.fills = self.settled = self.gross = self.fees = self.net = 0
        self.wins = self.losses = self.gains = self.loss_amount = 0
        self.peak = self.drawdown = 0
        self.executions = []

    def add(self, row, previous, venue, slot):
        observation = row["venues"].get(venue)
        if observation:
            self.protection = observation.get("protection")
            self.observed.add(slot)
            for key in FLAGS:
                field = observation.get(key)
                if field is True:
                    self.flags[key].add(slot)
                elif field is not False:
                    self.unknown[key].add(slot)

        last = row["books"][venue]
        if previous == last:
            return
        old = previous["decisions"] if previous else {}
        if not old.keys() <= last["decisions"].keys():
            raise ValueError("Missing prior decision")
        for key, decision in last["decisions"].items():
            if decision != old.get(key):
                self.changes.append({
                    "id": f"{venue}:{last['day']}:{key}:{row['seq']}",
                    "decision_id": f"{venue}:{last['day']}:{key}",
                    "state": decision["state"], "reason": decision.get("reason"),
                    "event_ms": decision["at"], "recorded_ms": row["at"],
                })

        before = _trades(previous) if previous else {}
        after = _trades(last)
        if not before.keys() <= after.keys():
            raise ValueError("Missing prior fill")
        self.fills += len(after.keys() - before.keys())
        for key, trade in after.items():
            prior = before.get(key)
            if prior is not None and any(prior[k] != trade[k] for k in ("buy", "opened_ms")):
                raise ValueError("Entry changed")
            if not prior or (prior["realized"] is None and trade["realized"] is not None):
                self.executions.append({
                    "id": f"{venue}:{key[0]}:{key[1]}:{row['seq']}",
                    "entry_in_window": prior is None, "symbol": trade["symbol"],
                    **{k: trade.get(k) for k in ("signal_ms", "opened_ms", "buy", "closed_ms",
                                                "sell", "fees", "realized")},
                })
            if prior and prior["realized"] is not None:
                if trade != prior:
                    raise ValueError("Settlement changed")
                continue
            if trade["realized"] is not None:
                gross = trade["sell"] - trade["buy"]
                if gross - trade["fees"] != trade["realized"]:
                    raise ValueError("Settlement mismatch")
                self.settled += 1
                self.gross += gross
                self.fees += trade["fees"]
                result = trade["realized"]
                self.net += result
                self.wins += int(result > 0)
                self.losses += int(result < 0)
                self.gains += max(0, result)
                self.loss_amount += max(0, -result)
                self.peak = max(self.peak, self.net)
                self.drawdown = max(self.drawdown, self.peak - self.net)

    def view(self, book, elapsed):
        trades = _trades(book).values()
        reasons = Counter(d["reason"] or "UNKNOWN" for d in self.changes if d["state"] == "BLOCKED")
        due = self.protection in ("DUE_UNPRICED", "UNRESOLVED")
        return {
            "observed": len(self.observed),
            "missed_complete": elapsed - sum(s < elapsed for s in self.observed),
            "minutes": {k: len(v) for k, v in self.flags.items()},
            "unknown": {k: len(v - self.flags[k]) for k, v in self.unknown.items()},
            "fills": self.fills, "settled": self.settled,
            "open": sum(t["closed_ms"] is None for t in trades),
            "unpriced": sum(t["realized"] is None and (t["closed_ms"] is not None or due) for t in trades),
            "protection": self.protection, "due": due,
            "reserved_paise": india_book.reserved(book),
            "pending": len(india_book.pending_signals(book)),
            "gross_paise": self.gross, "fees_paise": self.fees, "net_paise": self.net,
            "wins": self.wins, "losses": self.losses, "realized_drawdown_paise": self.drawdown,
            "win_rate": self.wins / self.settled if self.settled else None,
            "mean_win_paise": self.gains / self.wins if self.wins else None,
            "mean_loss_paise": -self.loss_amount / self.losses if self.losses else None,
            "expectancy_paise": self.net / self.settled if self.settled else None,
            "profit_factor": self.gains / self.loss_amount if self.loss_amount else None,
            "executions": list(self.executions),
            "blocked": dict(reasons), "decisions": list(self.changes),
        }


class _Window:
    def __init__(self, state, at):
        if (state["source"] != "SYNTHETIC" or state["paper_only"] is not True
                or state["order_authority"] is not False or state["enabled"] is not False):
            raise ValueError("Unexpected binding")
        self.index = (at - state["origin"]) // DAY
        self.start = state["origin"] + self.index * DAY
        self.books = {venue: _Venue() for venue in VENUES}
        self.last = None

    def update(self, state, pulses, at, *, complete=False):
        if not self.start <= at < self.start + DAY or state["at"] > at:
            raise ValueError("Invalid cutoff")
        for row in pulses:
            if (any(row[k] != state[k] for k in controller.META)
                    or row["at"] > at or row["at"] < state["origin"]
                    or (self.last and (row["seq"] != self.last["seq"] + 1
                                      or row["at"] <= self.last["at"]))):
                raise ValueError("Inconsistent checkpoint sequence")
            if row["at"] < self.start:
                if self.last:
                    raise ValueError("Multiple opening snapshots")
                for venue in VENUES:
                    self.books[venue].protection = row["venues"].get(venue, {}).get("protection")
            else:
                if not self.last and (self.index or (row["seq"] != 1 and not (complete and row["seq"] == 0))):
                    raise ValueError("Missing opening checkpoint")
                slot = (row["at"] - self.start) // MINUTE
                for venue in VENUES:
                    prior = self.last["books"][venue] if self.last else None
                    self.books[venue].add(row, prior, venue, slot)
            self.last = row
        if not self.last or any(self.last[k] != state[k] for k in
                                (*controller.META, "seq", "at", "epoch", "books", "venues", "phase")):
            raise ValueError("Incomplete checkpoint sequence")
        elapsed = 1440 if complete else (at - self.start) // MINUTE
        return {
            "source": "SYNTHETIC", "campaign": state["campaign"], "revision": state["revision"],
            "binding_version": controller.engine.BINDING.version, "enabled": state["enabled"],
            "number": self.index + 1, "start_ms": self.start, "end_ms": self.start + DAY, "as_of": at,
            "checkpoint": state["seq"], "last_ms": state["at"], "phase": state["phase"],
            "healthy": state["healthy"], "heartbeat_current": state["heartbeat_current"],
            "halt": state["halt"], "paper_only": True, "order_authority": False,
            "books": {v: self.books[v].view(state["books"][v], elapsed) for v in VENUES},
        }


def window(state, pulses, at):
    return _Window(state, at).update(state, pulses, at)


def _pages(profile, pin, summary, upper):
    """Pin an upper sequence. Release each read lock before decoding the page."""
    manifest = controller.config(profile, pin)
    with closing(controller.connect(profile)) as db:
        if summary.last:
            position = summary.last["seq"] + 1
        elif summary.index:
            # The controller enforces strictly increasing host timestamps.
            lo, hi = 0, upper
            while lo < hi:
                mid = (lo + hi + 1) // 2
                stamp, = db.execute("SELECT at FROM pulses WHERE seq=?", (mid,)).fetchone()
                if stamp < summary.start:
                    lo = mid
                else:
                    hi = mid - 1
            position = lo
        else:
            position = 1
        while position <= upper:
            batch = db.execute("SELECT * FROM pulses WHERE seq BETWEEN ? AND ? ORDER BY seq",
                               (position, min(position + 31, upper))).fetchall()
            if not batch or batch[0][0] != position:
                raise ValueError("Missing checkpoint")
            for item in batch:
                yield controller.decode(item, manifest)
            position = batch[-1][0] + 1


_lock = Lock()
_cached = None


def report(profile: Path, pin: str):
    """Keep one incremental window. Never cache a health verdict or a failed update."""
    global _cached
    if not _lock.acquire(blocking=False):
        raise ValueError("Report already in progress")
    try:
        state = controller.status(profile, pin)
        at = controller.now()
        key = (profile, pin, (at - state["origin"]) // DAY)
        summary = _cached[1] if _cached and _cached[0] == key else _Window(state, at)
        _cached = None
        result = summary.update(state, _pages(profile, pin, summary, state["seq"]), at)
        latest = controller.status(profile, pin)
        if latest["seq"] < state["seq"] or latest["epoch"] != state["epoch"]:
            raise ValueError("Controller changed during read")
        _cached = key, summary
        if latest["seq"] != state["seq"]:
            # The snapshot is a valid historical cutoff, but cannot attest to newer exposure.
            raise ValueError("New checkpoint available")
        for field in ("healthy", "heartbeat_current", "halt"):
            result[field] = latest[field]
        return result
    finally:
        _lock.release()


def publish_window(profile: Path, pin: str, number: int):
    """Seal one completed synthetic window without mutating its ledger or health."""
    if type(number) is not int or number < 1:
        raise ValueError("Window number must be positive")
    manifest = controller.config(profile, pin)
    end = manifest["origin"] + number * DAY
    with controller.exclusive(profile, "window-publisher"):
        # An observed checkpoint on or beyond the boundary prevents backfill.
        latest = controller.latest(profile, pin)
        if not end <= latest["at"] <= controller.now():
            raise ValueError("Unconfirmed cutoff")
        with closing(controller.connect(profile)) as db:
            row = db.execute("SELECT * FROM pulses WHERE at < ? ORDER BY at DESC LIMIT 1", (end,)).fetchone()
            state = controller.decode(row, manifest)
        summary = _Window(state, end - 1)
        state.update(healthy=None, heartbeat_current=None, halt=None)
        rows = [state] if state["seq"] == 0 else _pages(profile, pin, summary, state["seq"])
        result = summary.update(state, rows, end - 1, complete=True)
        result["closed_window"] = True
        result["checkpoint_sha"] = row[2]
        name = f"window-{number}.json"
        if len(controller.encode(result)) > 100_000:
            raise ValueError("Report exceeds file limit")
        try:
            published = controller.read_json(profile, name)
        except FileNotFoundError:
            controller.write_json(profile, name, result)
            published = controller.read_json(profile, name)
        if controller.digest(published) != controller.digest(result):
            raise ValueError("Conflicting published window")
        return result
