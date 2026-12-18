"""Build the offline Learning Journal inventory. No API server or connected account required."""
import argparse
import ast
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import get_args

from scripts.journal_examples import EXAMPLES, GLOSSARY, TOPICS


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "research_backend" / "app"
REQUIREMENTS = ("explanation", "example", "demo", "context_link", "practice", "live_binding")


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def reason_codes(path):
    """Only collect static engine outcomes. Runtime strings need a separate walkthrough."""
    result = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        values = []
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in ("finish", "halt", "event") and node.args:
                values.append(node.args[0])
            if name == "RuleResult" and len(node.args) > 1:
                values.append(node.args[1])
            values.extend(k.value for k in node.keywords if k.arg in ("reason", "status"))
        elif isinstance(node, ast.Assign):
            if any(getattr(t, "id", None) in ("reason", "status") for t in node.targets):
                values.append(node.value)
        for value in values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and re.fullmatch(
                    "[A-Z][A-Z_0-9]+", value.value):
                result.add(value.value)
    return sorted(result)


def backend():
    # Import after isolation. Several application modules create storage directories on import.
    from research_backend.app import (
        coach_lessons, crt_confluence, crt_ny, crt_phase7, crt_sessions, indicator_engine,
        learning, london_setup, portfolio_risk, recording_watch, strategy_catalog,
        strategy_definitions, strategy_midnight, three_candle_backtest,
    )
    from research_backend.app.markets import daily_engine, portfolio, structure
    from research_backend.app.markets import learning as market_learning

    def row(key, source, label=None, settings=None, version=None, market="FX", practice=None):
        return dict(id=key, source="research_backend/app/" + source + ".py",
                    label=label or key.split(".")[-1].replace("_", " "), settings=settings or {},
                    version=version, market=market, practice=practice)

    for spec in indicator_engine.catalog():
        yield row("indicator." + spec["id"], "indicator_engine", spec["label"], spec, spec["version"])
    for version in (1, 2):
        catalog = strategy_catalog.capability_catalog(version)
        for group in ("indicators", "observations", "unsupported"):
            for name, item in catalog[group].items():
                label = item.get("label", name) if isinstance(item, dict) else name
                yield row(f"builder.v{version}.{group}.{name.lower()}", "strategy_catalog", label,
                          item, version)
    for key in get_args(strategy_midnight.MidnightDefinition.model_fields["variant"].annotation):
        rules = strategy_midnight.rules_for(key)
        yield row("midnight." + key, "strategy_midnight", "Midnight " + key,
                  {"frames": strategy_midnight.FRAMES, "variant": rules["variants"][key],
                   "rules_digest": fingerprint(rules)}, 3)
    for key in crt_confluence.KINDS:
        yield row("crt.entry." + key.lower(), "crt_confluence", key, version=crt_confluence.VERSION)
    for key in crt_ny.MODES:
        yield row("crt.ny." + key, "crt_ny", "NY reversal " + key, version=crt_ny.VERSION)
    for name, module in (("crt_phase7", crt_phase7), ("crt_sessions", crt_sessions),
                         ("london_setup", london_setup)):
        yield row("strategy." + name, name, version=module.VERSION)

    # Split every literal option into its own lesson target, retaining the entire field contract.
    for prefix, model, scope in (
        ("watch", recording_watch.Rule, "FX"), ("risk", portfolio_risk.Limits, "FX"),
        ("order", portfolio_risk.Order, "FX"), ("command", portfolio_risk.Command, "FX"),
        ("management", strategy_definitions.ManagementPolicy, "FX"),
        ("policy", strategy_definitions.RiskPolicy, "FX"),
        ("crt.study", three_candle_backtest.Study, "FX"),
        ("crt.ny.study", three_candle_backtest.NewYorkStudy, "FX"),
        ("cash", portfolio.Rules, "India"), ("cash.filter", portfolio.Condition, "India"),
        ("cash.structure", structure.Structure, "India"), ("daily", daily_engine.Rules, "FX and India"),
    ):
        source = model.__module__.removeprefix("research_backend.app.").replace(".", "/")
        schema = model.model_json_schema()
        properties = schema.get("properties") or schema["$defs"][model.__name__]["properties"]
        for name, meta in properties.items():
            title = meta.get("title", name.replace("_", " "))
            yield row(f"{prefix}.{name}", source, title, meta, market=scope)
            for option in meta.get("enum", []):
                yield row(f"{prefix}.{name}.{str(option).lower()}", source,
                          f"{title} · {option}", dict(selected=option, field=meta), market=scope)

    for source in ("strategy_evaluator", "portfolio_engine", "forward_engine", "markets/forward", "markets/portfolio"):
        for code in reason_codes(APP / (source + ".py")):
            yield row("outcome." + source.replace("/", ".") + "." + code.lower(),
                      source, code, market="India" if source.startswith("markets/") else "FX")

    for key, skill in coach_lessons.COURSE.items():
        yield row("coach." + key, "coach_lessons", skill.title,
                  {"objective": skill.objective, "cases": len(skill.cases), "digest": fingerprint(asdict(skill))},
                  practice="coach/" + key)
    lesson = learning.LESSON
    yield row("drill." + lesson["id"], "learning", lesson["title"],
              {"digest": fingerprint(lesson)}, practice="learning/lessons/" + lesson["id"])
    for code, hint in market_learning.DRILLS.items():
        yield row("prompt." + code.lower(), "markets/learning", code, {"hint": hint}, market="FX and India")


def frontend():
    result = subprocess.run(["node", "frontend/scripts/journal-controls.mjs"], cwd=ROOT,
                            check=True, capture_output=True, encoding="utf-8", timeout=60)
    return json.loads(result.stdout)


def inventory(records, examples=EXAMPLES, glossary=GLOSSARY):
    items = {}
    for item in records:
        key = item["id"]
        if key in items:
            raise ValueError(f"Duplicate method {key}")
        if not (ROOT / item["source"]).is_file():
            raise ValueError(f"Missing source for {key}")
        items[key] = dict(item, digest=fingerprint(item), examples=[], glossary=None)
    for key, entry in glossary.items():
        if key not in items:
            raise ValueError(f"Unknown glossary target {key}")
        items[key]["glossary"] = entry
    for example_id, example in examples.items():
        for key in example["methods"]:
            if key not in items:
                raise ValueError(f"Unknown example target {key}")
            items[key]["examples"].append(example_id)

    for item in items.values():
        # Connections to partial material do not certify complete lessons.
        covered = set()
        if item["examples"]:
            covered.add("example")
        if item.get("practice"):
            covered.add("practice")
        item["missing"] = [k for k in REQUIREMENTS if k not in covered]
        item["status"] = "partial" if covered or item["glossary"] or item["id"].startswith("prompt.") else "missing"
    rows = sorted(items.values(), key=lambda t: t["id"])
    return dict(version=1, methods=rows, examples=examples, example_source="SYNTHETIC_LEARNING_ONLY", summary=dict(
        methods=len(rows), by_status=dict(Counter(r["status"] for r in rows)),
        by_family=dict(Counter(r["id"].split(".")[0] for r in rows)),
        missing=dict(Counter(k for r in rows for k in r["missing"])),
        controls_to_review=sum(bool(r["settings"].get("needsReview")) for r in rows
                               if r["id"].startswith("control.")),
    ))


def changes(previous, report):
    """Report changed source identities separately from new and retired methods."""
    if previous["version"] != report["version"]:
        raise ValueError("Incompatible inventory version")
    old = {m["id"]: m["digest"] for m in previous["methods"]}
    new = {m["id"]: m["digest"] for m in report["methods"]}
    return dict(added=sorted(new.keys() - old.keys()), removed=sorted(old.keys() - new.keys()),
                changed=sorted(k for k in new.keys() & old.keys() if new[k] != old[k]))


def profile_coverage(rows, previous=None):
    # Local version identities must never inflate or invalidate public source coverage.
    profile = inventory(rows, examples={}, glossary={})
    if previous and "profile" in previous:
        profile["changes"] = changes(previous["profile"], profile)
        profile["summary"]["change_counts"] = {k: len(v) for k, v in profile["changes"].items()}
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Write all methods and open gaps to stdout")
    parser.add_argument("--compare", type=Path, help="Compare method digests with a previous JSON report")
    parser.add_argument("--profile", type=Path, help="Optional unused offline portable restore")
    parser.add_argument("--manifest", type=Path, help="Matching backup manifest for --profile")
    args = parser.parse_args()
    if bool(args.profile) != bool(args.manifest):
        parser.error("Use --profile and --manifest together")
    previous = json.loads(args.compare.read_bytes()) if args.compare else None
    if args.profile:
        from scripts.journal_profiles import saved_versions
        try:
            profile = profile_coverage(saved_versions(args.profile, args.manifest), previous)
        except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
            parser.exit(1, "Saved version inventory failed. Check the offline restore and manifest.\n")
    with TemporaryDirectory(prefix="tf-journal-") as temp:
        os.environ.update(TRADEFORGE_STORAGE=temp, TRADEFORGE_DATA_DIR=str(Path(temp) / "research"))
        sys.modules["MetaTrader5"] = None
        report = inventory([*backend(), *frontend(), *topics()])
    if previous is not None:
        if any(m["id"].startswith("saved.") for m in previous["methods"]):
            parser.error("Use the complete report for comparison, not the saved-version subset")
        report["summary"]["changes"] = changes(previous, report)
    if args.profile:
        report["profile"] = profile
        report["summary"]["profile"] = profile["summary"]
    print(json.dumps(report if args.json else report["summary"], sort_keys=True, indent=2))


def topics():
    for group, labels in TOPICS.items():
        for key, label in labels.items():
            yield dict(id=group + "." + key, label=label, source="scripts/journal_examples.py",
                       settings={}, market="India" if group == "invest" else "FX and India")


if __name__ == "__main__":
    main()
