"""Local, read-only lookup of a verified historical broker comparison."""
from datetime import date
from functools import lru_cache
import json

from . import midnight_calendar as cal
from .config import STORAGE_ROOT
from .midnight_versions import rules_digest


HISTORY = STORAGE_ROOT / "midnight-history"
VARIANTS = ("strict", "sequential", "external", "context")


DEMO = "mt5:MetaQuotes-Demo"
EXNESS = "exness:standard"
DUKASCOPY = "dukascopy:archived"
V5_VARIANTS = (*VARIANTS, "normalized")
V6_VARIANTS = (*V5_VARIANTS, "reference")


def comparison_feed(manifest):
    feed = manifest["feed"]
    if feed == DEMO:
        return feed
    if (feed not in (EXNESS, DUKASCOPY) or manifest.get("broker_clock") != "UTC"
            or manifest.get("basis") != "bid/ask integer 1e-5"):
        raise ValueError("Unsupported Midnight quote source or units")
    sources = {(s["symbol"], s["month"]): s["sha256"] for s in manifest["sources"]}
    if not sources or len(sources) != len(manifest["sources"]):
        raise ValueError("Missing or duplicate broker monthly sources")
    for part in manifest["partitions"]:
        digest = sources.get((part["symbol"], part["day"][:7]))
        if not digest or part.get("source_sha256") != digest:
            raise ValueError("Broker partition has no matching monthly source")
    return feed


def make_pin(manifest_sha, calendar, variant, start, end, *, feed=DEMO, m1_sha=None):
    if variant not in (*V6_VARIANTS, "adaptive") or start > end:
        raise ValueError("Invalid comparison version or dates")
    pin = cal.inputs(manifest_sha, rules_digest(cal.RULES_PATH, variant), calendar, rollover=True)
    pin.pop("id")
    if variant in ("normalized", "reference", "adaptive"):
        if not m1_sha:
            raise ValueError("Missing verified-minute hash")
        pin.update(previous_fx_day="verified_same_broker_m1_v1", m1_sha256=m1_sha)
    if feed in (EXNESS, DUKASCOPY):
        pin["quote_feed"] = feed
    elif feed != DEMO:
        raise ValueError("Unsupported comparison feed")
    pin.update(window={"start": str(start), "end": str(end)}, workflow=variant)
    return {"id": cal.sha(cal.canonical(pin)), **pin}


@lru_cache(maxsize=12)
def _verified(raw, manifest_bytes, calendar_bytes, m1_sha=None):
    receipt = json.loads(raw)
    manifest_sha = cal.sha(manifest_bytes)
    feed = comparison_feed(json.loads(manifest_bytes))
    if receipt["feed"] != feed:
        raise ValueError("Comparison broker mismatch")
    start, end = (date.fromisoformat(receipt[k]) for k in ("start", "end"))
    calendar = cal._parse_calendar(calendar_bytes)
    result = []
    variants = VARIANTS if "context" in receipt["pins"] else VARIANTS[:-1]
    if "normalized" in receipt["pins"]:
        variants = V5_VARIANTS
    if "reference" in receipt["pins"]:
        variants = V6_VARIANTS
    for variant in variants:
        pin = make_pin(manifest_sha, calendar, variant, start, end, feed=feed, m1_sha=m1_sha)
        if pin != receipt["pins"][variant]:
            raise ValueError("Comparison hashes changed. Rerun the comparison.")
        result.append((pin, calendar))
    return result


def _runs_at(directory):
    for folder in ("comparison-v6", "comparison-v5", "comparison-v4", "comparison"):
        receipt = directory / folder / "receipt.json"
        if not receipt.is_file():
            continue
        try:
            pairs = _verified(receipt.read_bytes(), (directory/"manifest.json").read_bytes(),
                              (directory/"calendar.json").read_bytes(),
                              cal.sha((directory/"verified-m1.json").read_bytes()) if folder in ("comparison-v5", "comparison-v6") else None)
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            continue  # Never substitute another archive for a broken pin.
        yield from pairs
        # A distinct adaptive policy pin over the same verified input archive.
        for pin, calendar in pairs:
            if pin["workflow"] == "reference":
                window = pin["window"]
                yield make_pin(pin["quote_manifest_sha256"], calendar, "adaptive",
                               date.fromisoformat(window["start"]), date.fromisoformat(window["end"]),
                               feed=pin.get("quote_feed",DEMO), m1_sha=pin["m1_sha256"]), calendar


def _archives():
    return HISTORY, HISTORY / "independent", HISTORY / "sources", HISTORY / "brokers-mt5", HISTORY / "exness", HISTORY / "dukascopy"


def local_runs():
    runs = {}
    for directory in _archives():
        for pin, calendar in _runs_at(directory):
            runs.setdefault(pin["id"], (pin, calendar))
    return list(runs.values())


def archive_for(pin):
    for directory in _archives():
        if any(candidate == pin for candidate, _ in _runs_at(directory)):
            return directory
    raise ValueError("Verified comparison archive is unavailable")
