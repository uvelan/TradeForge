"""Register and run the read-only Midnight paper monitor against three pinned research studies."""
import argparse
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from research_backend.app import midnight_monitor as monitor
from research_backend.app.config import STORAGE_ROOT
from research_backend.app.midnight_market import NY, stamp
from scripts.midnight_continuation import digest, fingerprint
from scripts.midnight_forward import code_hash
from scripts.midnight_learning import FEEDS, canonical, require
from scripts.midnight_prospective import next_day
from scripts.midnight_regime import signature

PAIRS = ["AUDUSD", "GBPUSD"]
STUDIES = ("forward", "continuation", "regime")


def study_root():
    return Path(os.getenv("TRADEFORGE_MONITOR_STUDY", STORAGE_ROOT / "runtime/midnight-monitor-reviewed-20261217"))


def inputs():
    return [Path(os.getenv(f"TRADEFORGE_{name.upper()}_STUDY",
                           STORAGE_ROOT / f"runtime/midnight-{name}-20261217")) for name in STUDIES]


def policy_hash():
    return sha256((digest(Path(monitor.__file__)) + digest(Path(__file__)) + signature()).encode()).hexdigest()


def publish(path, payload):
    """Atomic and non-overwriting, even if two workers finish simultaneously."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(canonical(payload).encode())
    try:
        os.link(tmp.name, path)
    finally:
        Path(tmp.name).unlink()


def registrations(roots):
    docs = [json.loads((r / "registration.json").read_bytes()) for r in roots]
    for name, doc, expected in zip(STUDIES, docs, (code_hash(), fingerprint(), signature()), strict=True):
        require(doc["candidate"] == name and doc["control"] == "execution" and doc["code"] == expected
                and doc["automatic_promotion"] is False and doc["pairs"] == PAIRS
                and doc["feeds"] == docs[0]["feeds"] and set(doc["feeds"]) == set(FEEDS),
                "Wrong study or changed training population")
    return docs


def historical(roots, docs, broker):
    run = docs[0]["feeds"][broker]["run"]
    ledgers = []
    for root, name in zip(roots, STUDIES, strict=True):
        folder = root / broker
        raw = (folder / "historical.jsonl").read_bytes()
        receipt = json.loads((folder / "receipt.json").read_bytes())
        primary = name == "forward"
        require(receipt["pin" if primary else "run"] == run
                and receipt["registration"] == digest(root / "registration.json")
                and receipt["sha256" if primary else "ledger"] == sha256(raw).hexdigest(),
                "Changed historical ledger")
        ledgers.append(map(json.loads, raw.splitlines()))
    result = {}
    for rows in zip(*ledgers, strict=True):
        s = monitor.reconcile(*rows, run)
        key = s["day"], s["symbol"]
        require(key not in result and s["symbol"] in PAIRS
                and s["day"] <= docs[0]["feeds"][broker]["end"], "Duplicate or invalid session")
        result[key] = s
    require(result, "Empty history")
    start = date.fromisoformat(min(result)[0])
    end = date.fromisoformat(docs[0]["feeds"][broker]["end"])
    expected = {(str(start + timedelta(days=i)), pair) for i in range((end - start).days + 1)
                if (start + timedelta(days=i)).weekday() < 5 for pair in PAIRS}
    require(result.keys() == expected, "Missing historical session")
    return result


def register(root, roots):
    docs = registrations(roots)
    code = policy_hash()
    raw = {b: historical(roots, docs, b) for b in FEEDS}
    results = {}
    for broker, rows in raw.items():
        confirmed = [monitor.confirm(broker, rows[k], {p: raw[p][k] for p in monitor.PEERS[broker]})
                     for k in sorted(rows)]
        results[broker] = {pair: monitor.evaluate([s for s in confirmed if s["symbol"] == pair])
                           for pair in PAIRS}
    now = datetime.now(UTC)
    start = max(now.astimezone(NY).date() + timedelta(days=1),
                *(date.fromisoformat(d["first_session"]) for d in docs))
    while start.weekday() > 4:
        start += timedelta(days=1)
    require(code == policy_hash(), "Monitor changed during registration")
    doc = dict(registered=now.isoformat(), first_session=str(start), code=code, feeds=docs[0]["feeds"],
               sources=docs, automatic_promotion=False, live_execution=False,
               historical=sha256(canonical(results).encode()).hexdigest())
    if (root / "historical.json").exists():
        require(digest(root / "historical.json") == doc["historical"], "Conflicting history")
    else:
        publish(root / "historical.json", results)
    publish(root / "registration.json", doc)
    print("First paper session", start, flush=True)


def checked(root, roots):
    doc = json.loads((root / "registration.json").read_bytes())
    require(doc["code"] == policy_hash() and doc["sources"] == registrations(roots)
            and doc["feeds"] == doc["sources"][0]["feeds"] and doc["automatic_promotion"] is False
            and doc["live_execution"] is False, "Monitor registration changed")
    require(doc["first_session"] >= max(d["first_session"] for d in doc["sources"])
            and date.fromisoformat(doc["first_session"]).weekday() < 5, "Invalid paper start")
    return doc


class SourceIndex:
    """Bound verification to one operation. Never reuse a prior poll's hashes."""
    def __init__(self):
        self.horizons = {}
        self.manifests = {}

    def horizon(self, folder, study):
        if folder not in self.horizons:
            self.horizons[folder] = next_day(folder, study)[0]
        return self.horizons[folder]

    def manifest(self, directory, expected):
        if directory not in self.manifests:
            self.manifests[directory] = {digest(p): p for p in directory.glob("*/ticks/manifest.json")}
        path = self.manifests[directory].get(expected)
        require(path is not None, "Missing verified broker capture")
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == expected, "Broker manifest changed")
        return path, json.loads(raw)


def source_day(doc, roots, broker, day, index, verify_ticks):
    rows = []
    hashes = []
    for root, study in zip(roots, doc["sources"], strict=True):
        folder = root / "prospective" / broker
        path = folder / f"{day}.json"
        if index.horizon(folder, study) <= day:
            require(not path.exists(), "Gap in source observations")
            return None
        raw = path.read_bytes()
        entry = json.loads(raw)
        scored = datetime.fromisoformat(entry["scored"])
        require(entry["broker"] == broker and entry["day"] == str(day) and scored.tzinfo is not None
                and stamp(day, 5) + 60 <= scored.timestamp() <= datetime.now(UTC).timestamp()
                and [s["symbol"] for s in entry["sessions"]] == PAIRS
                and all(s["day"] == str(day) for s in entry["sessions"]), "Invalid forward session")
        if not hashes:
            manifest, archive = index.manifest(root / "captures" / broker, entry["quotes"])
            from research_backend.app.midnight_history import comparison_feed
            require(comparison_feed(archive) == FEEDS[broker], "Wrong archive feed")
            for s in entry["sessions"]:
                partitions = [p for p in archive["partitions"] if p["symbol"] == s["symbol"]
                              and p["day"] == str(day)]
                require(len(partitions) == 1 and partitions[0]["sha256"] == s["partition"],
                        "Unverified broker partition")
                if verify_ticks:
                    file = partitions[0]["file"]
                    path = manifest.parent / file
                    require(path.name == file and not path.is_symlink() and digest(path) == s["partition"],
                            "Capture partition changed before publication")
        if hashes:
            require(entry["capture"] == hashes[0], "Different control receipt")
        hashes.append(sha256(raw).hexdigest())
        rows.append(entry["sessions"])
    data = []
    for group in zip(*rows, strict=True):
        require(group[0]["partition"] == group[2]["partition"], "Different tick partition")
        data.append(monitor.reconcile(*group, doc["feeds"][broker]["run"]))
    return hashes, data


def matched_day(doc, roots, broker, day, index, *, verify_ticks=False):
    samples = {}
    missing = []
    for b in (broker, *monitor.PEERS[broker]):
        sample = source_day(doc, roots, b, day, index, verify_ticks)
        if sample is None:
            missing.append(b)
        else:
            samples[b] = sample
    if missing:
        return None, missing
    sessions = [monitor.confirm(broker, session, {p: samples[p][1][i] for p in monitor.PEERS[broker]})
                for i, session in enumerate(samples[broker][1])]
    return dict(day=str(day), broker=broker, inputs={b: s[0] for b, s in samples.items()},
                sessions=sessions), []


def synchronize(root, roots, doc, broker):
    directory = root / "prospective" / broker
    # Check the existing tail against all three source receipts before extending it.
    # Both symbols are verified against the same receipt in matched_day.
    performance(root, roots, broker, PAIRS[0], "prospective")
    index = SourceIndex()
    while True:
        day, previous = next_day(directory, doc)
        if datetime.now(UTC).timestamp() < stamp(day, 5) + 60:
            return
        row, missing = matched_day(doc, roots, broker, day, index, verify_ticks=True)
        if missing:
            return
        require(checked(root, roots) == doc, "Changed monitor registration")
        publish(directory / f"{day}.json", dict(row, previous=previous))


def performance(root, roots, broker, pair, scope):
    doc = checked(root, roots)
    directory = root / "prospective" / broker
    upcoming, _ = next_day(directory, doc)
    index = SourceIndex()
    if scope == "historical":
        raw = (root / "historical.json").read_bytes()
        require(sha256(raw).hexdigest() == doc["historical"], "Changed historical summary")
        result = json.loads(raw)[broker][pair]
        result["review"] = []
    else:
        sessions = []
        for path in sorted(directory.glob("*.json")):
            day = date.fromisoformat(path.stem)
            require(doc["first_session"] <= path.stem < str(upcoming) and day.weekday() < 5
                    and path.stem == str(day), "Unverified paper date")
            record = json.loads(path.read_bytes())
            record.pop("previous")
            expected, _ = matched_day(doc, roots, broker, day, index)
            require(record == expected, "Paper results differ from verified receipts")
            sessions.extend(s for s in record["sessions"] if s["symbol"] == pair)
        result = monitor.evaluate(sessions)
    waiting = datetime.now(UTC).timestamp() < stamp(upcoming, 5) + 60
    missing = [] if waiting or scope == "historical" else matched_day(doc, roots, broker, upcoming, index)[1]
    return dict(**result, broker=broker, pair=pair, scope=scope, peers=monitor.PEERS[broker],
                first_session=doc["first_session"], next_session=str(upcoming), missing=missing,
                waiting=waiting, review_days=monitor.REVIEW_DAYS,
                run=doc["feeds"][broker]["run"], live_execution=False, automatic_promotion=False)


def report(root, roots):
    doc = checked(root, roots)
    for broker in FEEDS:
        synchronize(root, roots, doc, broker)
        for pair in PAIRS:
            for scope in ("historical", "prospective"):
                result = performance(root, roots, broker, pair, scope)
                print(broker, pair, scope, result["sessions"], result["next_policy"],
                      result["stops"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("register", "sync"))
    parser.add_argument("--root", type=Path, default=study_root())
    args = parser.parse_args()
    if args.action == "register":
        register(args.root, inputs())
    report(args.root, inputs())
