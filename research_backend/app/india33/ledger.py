"""Append-only synthetic INR fixture. No broker, provider, or account connection.

Each command is a single SQLite transaction. The expected version defaults to
the current version under the write lock. Supply expected_version when acting
on a prior snapshot. Receipt identifiers are the event IDs. Callers must pass
validated synthetic observations and verified clearing dates (see ledger_state).
"""

import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path

from .ledger_contract import SCHEMA, Denied, Policy, amount, check
from .ledger_state import Transition, dispute, identity, initial, summarize

COMMANDS = frozenset(
    "reserve buy cancel trigger commit release sell deadline price payment split "
    "fractional dividend mark recover_split reconnect simulate supervise tighten".split()
)


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def reduce_event(s, p, entry):
    event, at, kind = entry["id"], entry["at"], entry["kind"]
    check(s["at"] <= at and s["version"] + 1 == entry["version"], "ledger chronology")
    if kind == "conflict":
        fields = entry["fields"]
        claim = s["claims"].get(fields.get("execution"), {})
        dispute(s, event, fields.get("lot") or claim.get("lot"))
    else:
        check(kind in COMMANDS, "unknown command")
        try:
            getattr(Transition(s, p, event, at), kind)(**entry["fields"])
        except Denied:
            raise
        except (TypeError, KeyError, ValueError, OverflowError, OSError) as exc:
            raise Denied("missing or malformed command evidence") from exc
    s.update(at=at, version=entry["version"])
    summarize(s, p)


class Ledger:
    def __init__(self, path=None, policy=None):
        if policy is None:
            policy = Policy()
        check(type(policy) is Policy, "fixture policy required")
        self.policy = policy
        if path is not None:
            path = Path(path).absolute()
            check(
                path.name.endswith(".india33.sqlite")
                and path.is_relative_to(Path(tempfile.gettempdir()).resolve())
                and not str(path).startswith(("//", "\\\\"))
                and path.resolve() == path
                and (not path.exists() or (path.is_file() and path.stat().st_nlink == 1)),
                "fixture path",
            )
        self.db = sqlite3.connect(path or ":memory:", timeout=5)
        self.manifest = encode(vars(policy))
        self.root = digest(self.manifest)
        try:
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                names = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not names:
                    self.db.execute(
                        "CREATE TABLE mandate (id INTEGER PRIMARY KEY CHECK(id=1), "
                        "policy TEXT NOT NULL, tip TEXT NOT NULL)"
                    )
                    self.db.execute("INSERT INTO mandate VALUES(1,?,?)", (self.manifest, self.root))
                    self.db.execute(
                        "CREATE TABLE journal (version INTEGER PRIMARY KEY, "
                        "event TEXT UNIQUE NOT NULL, body TEXT NOT NULL)"
                    )
                check(not names or names == {"mandate", "journal"}, "foreign database")
                self._read()
        except BaseException:
            self.close()
            raise

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _read(self):
        manifest = self.db.execute("SELECT policy,tip FROM mandate WHERE id=1").fetchone()
        check(manifest and manifest[0] == self.manifest, "mandate mismatch")
        tip = self.root
        entries = []
        for version, event, body in self.db.execute("SELECT version,event,body FROM journal ORDER BY version"):
            row = json.loads(body)
            check(version == len(entries) + 1 == row["version"] and event == row["id"], "journal sequence")
            tip = digest(tip + body)
            entries.append(row)
        check(tip == manifest[1], "journal integrity")
        return entries, tip

    def journal(self):
        with self.db:
            self.db.execute("BEGIN")
            return self._read()[0]

    def _replay(self, entries):
        s = initial()
        summarize(s, self.policy)
        for row in entries:
            reduce_event(s, self.policy, row)
        return s

    def snapshot(self):
        return self._replay(self.journal())

    def apply(self, event_id, kind, at_ms, *, expected_version=None, **fields):
        identity(event_id, kind)
        check(
            kind in COMMANDS
            and not event_id.startswith("conflict-")
            and all(type(x) in (int, str, bool, type(None)) for x in fields.values()),
            "unsupported command",
        )
        amount(at_ms)
        check(len(encode(fields)) <= 4096, "bounded fixture event")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            entries, tip = self._read()
            for i, previous in enumerate(entries):
                if previous["id"] != event_id:
                    continue
                if (
                    kind == previous["kind"]
                    and previous["at"] == at_ms
                    and encode(fields) == encode(previous["fields"])
                ):
                    return self._replay(entries[: i + 1])
                fields = dict(original=event_id, evidence=digest(encode([kind, at_ms, fields])))
                for ref in ("lot", "execution"):
                    if ref in previous["fields"]:
                        fields[ref] = previous["fields"][ref]
                event_id = "conflict-" + digest(encode(fields))
                if any(e["id"] == event_id for e in entries):
                    return self._replay(entries)
                kind, at_ms = "conflict", max(entries[-1]["at"], at_ms)
                break
            if expected_version is not None and kind != "conflict":
                check(amount(expected_version) == len(entries), "stale version")
            state = self._replay(entries)
            entry = dict(
                schema=SCHEMA,
                policy=self.root,
                trial=self.policy.trial,
                version=len(entries) + 1,
                id=event_id,
                kind=kind,
                at=at_ms,
                fields=fields,
            )
            reduce_event(state, self.policy, entry)
            body = encode(entry)
            self.db.execute("INSERT INTO journal VALUES(?,?,?)", (entry["version"], event_id, body))
            self.db.execute("UPDATE mandate SET tip=? WHERE id=1", (digest(tip + body),))
            return state


def demo():
    """Frozen synthetic split, partial disposal and delayed clearing receipt."""
    t = 1_767_240_000_000
    listing = dict(issuer="SYN-01", venue="NSE", instrument="SIM-01", generation=1)
    with Ledger() as book:
        book.apply(
            "plan",
            "reserve",
            t,
            **listing,
            lot="lot-1",
            sector="fixture",
            limit=60000,
            stop=55000,
            target=62000,
            tick=1,
            entry_fee=0,
            exit_fee=0,
            expires=t + 1000,
            due=t + 86400000,
            latency=1,
            session="2026-01-01",
            horizon="swing",
        )
        book.apply(
            "purchase", "buy", t + 5, **listing, lot="lot-1", price=60000, observed=t + 2, received=t + 3, quote="ask-1"
        )
        book.apply("split-1", "split", t + 6, lot="lot-1", new=2, old=1, tick=1)
        book.apply("barrier", "trigger", t + 10, lot="lot-1", price=27000, quote="bid-1", reason="stop")
        book.apply("dispatch", "commit", t + 11, lot="lot-1", intent="exit-1", quantity=1)
        book.apply(
            "sale",
            "sell",
            t + 20,
            **listing,
            lot="lot-1",
            intent="exit-1",
            execution="trade-1",
            quantity=1,
            price=27000,
            sale_fee=0,
            executed=t + 20,
            observed=t + 15,
            received=t + 16,
            quote="bid-2",
            clears="2026-01-03",
        )
        summary = book.apply("credit", "payment", t + 172800000, execution="trade-1", amount=20000)
        return dict(summary=summary, journal=book.journal())
