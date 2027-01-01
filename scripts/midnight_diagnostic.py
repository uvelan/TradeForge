"""Compare two independently captured current-engine runs against the pinned historical evidence."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path

from research_backend.app import midnight_execution
from scripts import midnight_backtest
from scripts.verify_saved_midnight import DOCS, ROOT, canonical, digest, frozen

MAIN = "b530621d52aa49ebc4e1df267f49b5718ddd12c1"
MAIN_IMPLEMENTATION = "cfba3cbe19825199971eeb3b2f7d50a09897567bfc8fef1088abc7c2fe7e83cd"
ENGINE = "43a41b43c6d531b8d0e3d1bb701914779385b39bda9628bd5672b09246ce1d58"
RECEIPTS = {
    "approved": "ba0d501ba03c1b11398f87ca849e106c81b2a781e688cc41d3bda88db52be4a5",
    "control": "5e3c1d4d2f133ee167fdc19062fae3e5153ec37e18b3ac2c692f8879a53fa08b",
}
HARNESS = (
    "scripts/midnight_diagnostic.py",
    "scripts/research_offline_history.py",
    "scripts/verify_saved_midnight.py",
    "scripts/t10_numerical_acceptance.py",
    "scripts/u01_comparison_archive.py",
    "scripts/verification_sources.py",
)


def _hash(path):
    if path.resolve(strict=True) != path:
        raise ValueError("Linked implementation file")
    return sha256(path.read_bytes().replace(b"\r\n", b"\n"))


def _manifest(names):
    result = sha256()
    for name in sorted(names):
        result.update(name.encode() + b"\0" + _hash(ROOT / name).digest())
    return result.hexdigest()


def identity(leg):
    """Bind the application independently of the overlay on the clean Git export."""
    engine = ROOT / "research_backend/app/midnight_execution.py"
    if (
        leg not in ("main", "candidate")
        or Path(midnight_execution.__file__).resolve(strict=True) != engine
        or midnight_backtest.simulate is not midnight_execution.simulate
        or _hash(engine).hexdigest() != ENGINE
    ):
        raise ValueError("Unexpected simulator")
    paths = [
        p.relative_to(ROOT).as_posix()
        for folder in ("research_backend/app", "tradeforge", "scripts")
        for p in (ROOT / folder).rglob("*")
        if p.suffix in (".py", ".json")
        and (folder != "scripts" or p.name.startswith("midnight_"))
        and p.relative_to(ROOT).as_posix() not in HARNESS
    ]
    implementation = _manifest(paths)
    if leg == "main" and implementation != MAIN_IMPLEMENTATION:
        raise ValueError("Expected the clean main implementation")
    return dict(
        leg=leg,
        main_commit=MAIN,
        engine_sha256=ENGINE,
        implementation_sha256=implementation,
        harness_sha256=_manifest(HARNESS),
    )


def expected_history():
    """Independently derive the exact two-field deltas, without modifying any observed case."""
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions")
    result = {}
    for mode, pin in RECEIPTS.items():
        if _hash(DOCS / mode / "receipt.json").hexdigest() != pin:
            raise ValueError("Unapproved archive receipt")
        _, sessions, cases = frozen(DOCS, mode)
        for variant in ("strict", "baseline"):
            strict = variant == "strict"
            days = [[s["symbol"], s["day"], digest(s)] for s in sessions if s["variant"] == variant]
            rows, proofs = [], []
            for case in cases:
                if case["variant"] != variant:
                    continue
                observed = digest(case)
                events = case["events"]
                if (
                    not strict
                    and case.get("first_blocker") == "SESSION_END"
                    and events
                    and events[-1].get("state") == "unfilled"
                    and events[-1].get("reason") == "SESSION_END"
                ):
                    observed = digest(
                        dict(
                            case, first_blocker="NO_RETEST", events=[*events[:-1], dict(events[-1], reason="NO_RETEST")]
                        )
                    )
                    proofs.append(
                        dict(
                            sample_sha256=digest([case["session"], case["id"]]),
                            difference="pending_expiry_reason",
                            archive_sha256=digest(case),
                            observed_sha256=observed,
                        )
                    )
                rows.append([case["id"], observed])
            if len(days) != 522 or len(rows) != (1895 if strict else 1893) or len(proofs) != (0 if strict else 17):
                raise ValueError("Unexpected frozen population")
            result[f"{variant}-{mode}"] = dict(
                sessions=len(days),
                cases=len(rows),
                duplicate_cases=0,
                missing_cases=0,
                extra_cases=0,
                mismatched_cases=len(proofs),
                differences={} if strict else {"pending_expiry_reason": 17},
                projection_sha256=digest(days + rows),
                proofs=sorted(proofs, key=lambda p: p["sample_sha256"]),
            )
    return result


def compare(main, candidate):
    """Compare full redacted receipts. A dual pass never changes either archive verdict."""
    current = identity("candidate")
    sources = main["diagnostic"]["sources_sha256"]
    if not re.fullmatch("[0-9a-f]{64}", sources):
        raise ValueError("Invalid source digest")
    chart = dict(
        candle_count=24,
        closed_prefixes_checked=25,
        append_invariance_checks=24,
        fixed_cutoff_future_input_checks=24,
        one_second_before_close_checks=24,
    )
    history = expected_history()
    expected = dict(
        historical_only=True,
        browser_restart_verified=False,
        simulator="current",
        archive_exact=False,
        charts=dict(EURUSD=chart, GBPUSD=chart),
        midnight=history,
    )
    for leg, receipt in (("main", main), ("candidate", candidate)):
        identity_fields = dict(current, sources_sha256=sources, leg=leg)
        if leg == "main":
            identity_fields["implementation_sha256"] = MAIN_IMPLEMENTATION
        if canonical(receipt) != canonical(dict(expected, diagnostic=identity_fields)):
            raise ValueError(f"Unexpected {leg} evidence")
    return dict(
        dual_reference=True,
        archive_exact=False,
        main_commit=MAIN,
        historical_only=True,
        browser_restart_verified=False,
        engine_sha256=ENGINE,
        main_sha256=digest(main),
        candidate_sha256=digest(candidate),
        history_sha256=digest(history),
        differences={"SESSION_END_to_NO_RETEST": 34},
    )


def _unique(items):
    row = dict(items)
    if len(row) != len(items):
        raise ValueError("Duplicate receipt key")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("main", "candidate"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.main.samefile(args.candidate):
            raise ValueError("Separate captures required")
        result = compare(
            *(json.loads(path.read_bytes(), object_pairs_hook=_unique) for path in (args.main, args.candidate))
        )
    except Exception as exc:
        raise SystemExit("Dual reference failed (" + type(exc).__name__ + ")") from None
    print(canonical(result))


if __name__ == "__main__":
    main()
