"""Offline India 3.3 study rehearsal. No provider, account or raw-data interface.

This registry models one authority in a disposable directory. Reviewer identities
and training attestations are synthetic. The sidecar detects stale SQLite restores
relative to that directory. Neither a copied directory nor fixture identities are
a trust anchor for real studies. No verdict here enables trading.
"""

import json
import os
import sqlite3
import tempfile
from bisect import bisect_right
from contextlib import closing, contextmanager
from pathlib import Path
from unicodedata import normalize

from .study_contract import (
    DEFAULT_GRAPH,
    GRAPHS,
    RULES,
    canonical,
    digest,
)
from .study_replay import JOB, verify_output
from .study_replay import synthetic_job as _synthetic_job
from .study_stats import bounds as bounds
from .study_stats import check_plan
from .study_stats import clears as clears
from .study_stats import feasible as feasible
from .study_stats import paired as paired
from .study_stats import qualify as qualify
from .study_stats import tail as tail
from .study_stats import training_power as training_power

DEVELOPMENT_END = 1798761599999  # Through 31 December 2026 UTC
ROLES = {"safety": "safety-reviewer", "research": "research-reviewer"}


def _identity(value):
    return "".join(c for c in normalize("NFKC", value).casefold() if c.isalnum())


def _session(ms):
    return (ms + 19_800_000) // 86_400_000  # India local date


def _require(ok):
    if not ok:
        raise ValueError("Invalid or stale rehearsal evidence")


def _hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def shards(parents):
    return tuple((i // 10000, digest(parents[i : i + 10000])) for i in range(0, len(parents), 10000))


def session_end(calendar, first, sessions):
    _require(tuple(sorted(set(calendar))) == tuple(calendar) and sessions > 0)
    index = calendar.index(first) + sessions - 1
    _require(index < len(calendar))
    return calendar[index]


def purge(calendar, boundary, embargo, labels):
    """Labels are (decision, max(planned end, exit, availability)) or unresolved.

    Exclude equality without a common order. Call with the longest embargo across
    family members. Return both retained and excluded parent indices.
    """
    _require(tuple(sorted(set(calendar))) == tuple(calendar) and 0 < embargo <= calendar.index(boundary))
    cutoff = calendar[calendar.index(boundary) - embargo]
    keep, excluded = [], []
    for i, (start, known) in enumerate(labels):
        (keep if known is not None and start <= known < cutoff else excluded).append(i)
    _require(keep)
    return tuple(keep), tuple(excluded)


def _check_family(f, graph):
    _require(f.graph == graph and tuple(p.plan.horizon for p in f.panels) in GRAPHS[graph])
    _require(f.feed.casefold() in ("synthetic", "synthetic-alias") and f.trial.strip() and f.vintage.strip())
    _require(f.job_digest == JOB and _hash(f.protocol_digest))
    _require(all(type(t) is int for t in (f.start_ms, f.end_ms, f.maturity_ms, f.expiry_ms)))
    _require(DEVELOPMENT_END < f.start_ms <= f.end_ms <= f.maturity_ms < f.expiry_ms)
    total = 0
    for p in f.panels:
        check_plan(p.plan)
        author = _identity(p.author)
        _require(author and author not in {_identity(name) for name in (*ROLES.values(), "coordinator")})
        _require(_hash(p.candidate_digest) and _hash(p.feasibility.training_digest))
        _require(p.plan.endpoints == f.panels[0].plan.endpoints)
        _require(len(p.arms) >= 3 and p.arms[0] == RULES[p.plan.horizon][1] and p.arms[-1] == "no-action")
        names = [name.strip().casefold() for name in (*p.arms, *p.discarded)]
        _require(all(names) and len(set(names)) == len(names))
        total += 4 * (len(names) - 2)
        _require(p.parents and p.partitions == shards(p.parents) and p.units)
        last = f.start_ms - 1
        starts = []
        for first, stop in p.units:
            _require(type(first) is int and type(stop) is int and last < first <= stop <= f.end_ms)
            _require(not starts or _session(first) > _session(last))
            if p.plan.horizon == "intraday":
                _require(_session(first) == _session(stop))
            starts.append(first)
            # Necessary elapsed-time bounds in addition to the signed calendar.
            days = {"swing": 19, "ownership": 360, "intraday": 0}[p.plan.horizon]
            _require(stop - first >= days * 86400000)
            last = stop
        seen = set()
        previous = f.start_ms
        listing_owners = {}
        for parent in p.parents:
            _require(all(type(x) is int for x in (parent.decision_ms, parent.start_ms, parent.end_ms)))
            _require(previous <= parent.decision_ms <= parent.start_ms <= parent.end_ms <= f.end_ms)
            previous = parent.decision_ms
            unit = bisect_right(starts, previous) - 1
            _require(unit >= 0 and previous <= p.units[unit][1])
            if p.plan.horizon == "intraday":
                _require(parent.end_ms <= p.units[unit][1])
            key = parent.issuer.strip().casefold(), previous, parent.setup.strip().casefold()
            _require(key[0] and key[2] and key not in seen)
            seen.add(key)
            _require(parent.routes and len({v for v, _ in parent.routes}) == len(parent.routes))
            for venue, listing in parent.routes:
                _require(venue in ("NSE", "BSE") and listing.strip())
                _require(listing_owners.setdefault((venue, listing.casefold()), key[0]) == key[0])
    _require(total <= f.panels[0].plan.endpoints)
    return total


def _rehearsal(directory):
    root = Path(directory).absolute()
    _require(root.name == "india33-rehearsal" and root.resolve() == root)
    _require(root.is_relative_to(Path(tempfile.gettempdir()).resolve()))
    return root


class StudyRegistry:
    """Single pinned SQLite authority for a synthetic test namespace."""

    @classmethod
    def create(cls, directory, graph_digest=DEFAULT_GRAPH):
        root = _rehearsal(directory)
        _require(graph_digest in GRAPHS)
        root.mkdir(exist_ok=False)
        with closing(sqlite3.connect(root / "registry.sqlite")) as db:
            db.execute("CREATE TABLE authority(graph TEXT, location TEXT, revision INTEGER)")
            db.execute("INSERT INTO authority VALUES (?,?,0)", (graph_digest, str(root)))
            db.execute("""
                CREATE TABLE studies(
                    trial TEXT PRIMARY KEY, first INTEGER, last INTEGER, identity TEXT UNIQUE,
                    manifest TEXT, budget INTEGER, endpoints INTEGER, status TEXT,
                    bundle TEXT, completion TEXT, incident TEXT
                )
            """)
            db.execute("""
                CREATE TABLE reviews(
                    identity TEXT, horizon TEXT, role TEXT, record TEXT, revoked INTEGER,
                    PRIMARY KEY(identity,horizon,role)
                )
            """)
            db.commit()
            (root / "witness").write_text(cls._fingerprint(db), encoding="ascii")
        return cls(root, graph_digest)

    def __init__(self, directory, graph_digest=DEFAULT_GRAPH):
        self.directory = _rehearsal(directory)
        self.graph = graph_digest
        self.path = self.directory / "registry.sqlite"
        self.witness = self.directory / "witness"
        with self._transaction():
            pass

    @staticmethod
    def _fingerprint(db):
        return digest(
            [
                list(map(tuple, db.execute("SELECT * FROM " + table + " ORDER BY rowid")))
                for table in ("authority", "studies", "reviews")
            ]
        )

    @contextmanager
    def _transaction(self):
        for path in (self.witness, self.path):
            _require(path.is_file() and path.resolve() == path and path.stat().st_nlink == 1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            authority = db.execute("SELECT * FROM authority").fetchone()
            _require(authority and authority["graph"] == self.graph and authority["location"] == str(self.directory))
            _require(self._fingerprint(db) == self.witness.read_text(encoding="ascii"))
            yield db
            if db.total_changes:
                db.execute("UPDATE authority SET revision=revision+1")
                # A failure between witness and commit disables the namespace.
                # Never automatically initialize over a missing or stale ledger.
                with self.witness.open("w", encoding="ascii") as witness:
                    witness.write(self._fingerprint(db))
                    witness.flush()
                    os.fsync(witness.fileno())
            db.commit()

    def register(self, f):
        cost = _check_family(f, self.graph)
        budget = f.panels[0].plan.endpoints
        with self._transaction() as db:
            # Every accepted alias and vintage denotes this same synthetic feed.
            _require(
                not db.execute("SELECT 1 FROM studies WHERE first<=? AND last>=?", (f.end_ms, f.start_ms)).fetchone()
            )
            previous = db.execute("SELECT budget,endpoints,trial FROM studies").fetchall()
            _require(all(row["budget"] == budget and row["trial"] != f.trial for row in previous))
            _require(sum(row["endpoints"] for row in previous) + cost <= budget)
            db.execute(
                "INSERT INTO studies VALUES (?,?,?,?,?,?,?,'RESERVED',NULL,NULL,NULL)",
                (f.trial, f.start_ms, f.end_ms, digest(f), canonical(f), budget, cost),
            )
        return digest(f)

    @staticmethod
    def _find(db, f):
        return db.execute("SELECT * FROM studies WHERE identity=?", (digest(f),)).fetchone()

    def state(self, f):
        with self._transaction() as db:
            row = self._find(db, f)
            return row["status"] if row else "UNKNOWN"

    def review(self, f, review, now):
        with self._transaction() as db:
            row = self._find(db, f)
            _require(row and review.family_digest == row["identity"] and review.role in ROLES)
            _require(review.reviewer == ROLES[review.role] and _hash(review.evidence_digest))
            _require(review.verdict in ("PASS", "HOLD", "FAIL") and review.signed_ms <= now < f.expiry_ms)
            _require(
                any(
                    p.plan.horizon == review.horizon and p.candidate_digest == review.candidate_digest for p in f.panels
                )
            )
            if review.role == "safety":
                _require(row["status"] == "RESERVED" and not review.output_digest)
            else:
                _require(self._valid(db, f, now) and row["completion"] and review.output_digest == row["completion"])
                output = json.loads(row["bundle"])[review.horizon]
                if review.verdict == "PASS":
                    _require(output["qualification"]["verdict"] == "PASS")
            try:
                db.execute(
                    "INSERT INTO reviews VALUES(?,?,?,?,0)",
                    (row["identity"], review.horizon, review.role, canonical(review)),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Review already filed") from exc

    def revoke(self, f, horizon, role):
        with self._transaction() as db:
            _require(
                db.execute(
                    "UPDATE reviews SET revoked=1 WHERE identity=? AND horizon=? AND role=?", (digest(f), horizon, role)
                ).rowcount
                == 1
            )

    def _valid(self, db, f, now):
        row = self._find(db, f)
        if not row or f.graph != self.graph or not f.maturity_ms <= now < f.expiry_ms:
            return False
        try:
            _check_family(f, self.graph)
        except ValueError:
            return False
        if db.execute(
            "SELECT 1 FROM studies WHERE identity<>? AND first<=? AND last>=?", (row["identity"], f.end_ms, f.start_ms)
        ).fetchone():
            return False
        for p in f.panels:
            evidence = db.execute(
                "SELECT record FROM reviews WHERE identity=? AND horizon=? AND role='safety' AND revoked=0",
                (row["identity"], p.plan.horizon),
            ).fetchone()
            if not evidence or not feasible(p):
                return False
            record = json.loads(evidence[0])
            if record["signed_ms"] > now or record["verdict"] != "PASS":
                return False
        return True

    def replay(self, f, now, *, actor="coordinator", rights=True):
        if actor != "coordinator" or rights is not True:
            return "HOLD"
        with self._transaction() as db:
            if not self._valid(db, f, now):
                return "HOLD"
            row = self._find(db, f)
            if row["status"] == "SPENT":
                return row["completion"] or "HOLD"
            identity = row["identity"]
            _require(
                db.execute(
                    "UPDATE studies SET status='SPENT',incident='unfinished' WHERE identity=? AND status='RESERVED'",
                    (identity,),
                ).rowcount
                == 1
            )
        # The durable SPENT transition precedes even the synthetic outcome job.
        try:
            bundle = _synthetic_job(f)
            _require(set(bundle) == {p.plan.horizon for p in f.panels})
            for p in f.panels:
                out = bundle[p.plan.horizon]
                verify_output(p, out)
                _require(out["denominator"] == len(p.parents) and out["opportunities"] == digest(p.parents))
                _require(out["units"] == p.units and set(out["arms"]) == set(out["portfolio"]) == set(p.arms))
                _require(
                    all(
                        len(out["arms"][k]) == len(p.parents) and len(out["portfolio"][k]) == len(p.units)
                        for k in p.arms
                    )
                )
            completion = digest([identity, bundle])
            with self._transaction() as db:
                _require(self._valid(db, f, now) and digest(f) == identity)
                _require(
                    db.execute(
                        "UPDATE studies SET bundle=?,completion=?,incident=NULL WHERE identity=? AND completion IS NULL",
                        (canonical(bundle), completion, identity),
                    ).rowcount
                    == 1
                )
            return completion
        except Exception as exc:
            with self._transaction() as db:
                db.execute("UPDATE studies SET incident=? WHERE identity=?", (type(exc).__name__, identity))
            return "HOLD"

    def validate(self, f, horizon, now):
        with self._transaction() as db:
            row = self._find(db, f)
            if not row or not row["completion"] or not self._valid(db, f, now):
                return None
            bundle = json.loads(row["bundle"])
            if horizon not in bundle or digest([row["identity"], bundle]) != row["completion"]:
                return None
            return dict(bundle[horizon], completion=row["completion"], output_digest=digest(bundle[horizon]))

    def decision(self, f, horizon, now):
        with self._transaction() as db:
            row = self._find(db, f)
            if not row:
                return "HOLD"
            records = db.execute(
                "SELECT record FROM reviews WHERE identity=? AND horizon=? AND revoked=0", (row["identity"], horizon)
            ).fetchall()
            verdicts = [json.loads(r[0])["verdict"] for r in records]
            if "FAIL" in verdicts:
                return "FAIL"
            if not row["completion"] or not self._valid(db, f, now):
                return "HOLD"
            return "PASS" if verdicts == ["PASS", "PASS"] else "HOLD"


def demo():
    """No observed units or read authority. Report only necessary minima."""
    return {
        horizon: {
            "verdict": "HOLD",
            "objective": "improvement",
            "enabled": False,
            "seal": "UNSPENT",
            "units": 0,
            "unit": unit,
            "required_units": 100,
            "hurdle_bp": hurdle,
            "comparator": comparator,
            "reasons": ["Insufficient complete units", "Training power and independent reviews unavailable"],
        }
        for horizon, (unit, comparator, hurdle, _) in RULES.items()
    }
