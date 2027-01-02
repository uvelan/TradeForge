"""Run a complete offline fit, held-out replay and ledger audit for one venue."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from scripts.entry_audit import audit
from scripts.entry_pipeline import read_config, run


def execute(training, training_hash, holdout, holdout_hash, output):
    fit = read_config(training, training_hash)
    test = read_config(holdout, holdout_hash)
    if any(fit[k] != test[k] for k in ("venue", "validation", "test")):
        raise ValueError("Mixed venues or chronology")
    if fit["months"][-1] >= fit["test"][:7] or fit["test"][:7] not in test["months"]:
        raise ValueError("Invalid partition")
    if fit["venue"] != "FX":
        if set(test["control"]) != set(fit["symbols"]) or any(
            test["symbols"].get(s) != k for s, k in fit["symbols"].items()
        ):
            raise ValueError("Changed control identity")
    output.mkdir(exist_ok=False)
    folder = output / "models"
    digest = run("fit", training, training_hash, folder, output / "fit.json")
    result = output / "holdout.json"
    run("evaluate", holdout, holdout_hash, folder, result, digest)
    report = audit(json.loads(result.read_bytes()), folder)
    with (output / "audit.json").open("x", encoding="utf8") as f:
        json.dump(report, f, allow_nan=False, indent=2)
    receipt = dict(
        venue=fit["venue"],
        diagnostic_only=True,
        order_authority=False,
        training=training_hash,
        holdout=holdout_hash,
        manifest=digest,
        status="incomplete" if report["incomplete"] else "audited",
        files={
            p.relative_to(output).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in sorted(output.rglob("*"))
            if p.is_file()
        },
    )
    with (output / "receipt.json").open("x", encoding="utf8") as f:
        json.dump(receipt, f, indent=2)
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("training", type=Path)
    p.add_argument("training_hash")
    p.add_argument("holdout", type=Path)
    p.add_argument("holdout_hash")
    p.add_argument("output", type=Path)
    args = p.parse_args()
    receipt = execute(**vars(args))
    print(receipt["venue"], receipt["status"], receipt["manifest"])
    if receipt["status"] != "audited":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
