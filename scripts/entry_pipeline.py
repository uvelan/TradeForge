"""Train and replay one independent research venue per invocation. No broker access."""

import argparse
import json
from datetime import date
from hashlib import sha256
from pathlib import Path

from scripts import entry_forecast as forecast
from scripts.execution_learning import boundaries


def read_config(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("Input manifest mismatch")
    config = json.loads(raw)
    months = config["months"]
    if not months or sorted(set(months)) != months:
        raise ValueError("Duplicate or unordered months")
    previous = None
    for month in months:
        d = date.fromisoformat(month + "-01")
        current = d.year * 12 + d.month
        if d.isoformat()[:7] != month or (previous is not None and current != previous + 1):
            raise ValueError("Missing month")
        previous = current
    boundaries(config["validation"], config["test"])
    if not config["test"].endswith("-01"):
        raise ValueError("Use full test months")
    forecast.features(config["venue"])
    return config


def run(stage, path, expected, folder, output, model_digest=None):
    config = read_config(path, expected)
    venue = config["venue"]
    if venue == "FX":
        from scripts import fx_entry_pipeline as study
    else:
        from scripts import india_entry_pipeline as study
    test = config["test"]
    if output.exists():
        raise FileExistsError(output)
    if stage == "fit":
        if config["months"][-1] >= test[:7] or model_digest is not None:
            raise ValueError("Test leakage or unexpected model")
        coverage = {}
        rows, gross = zip(*study.development(config, coverage), strict=True)
        digest = forecast.fit(folder, venue, rows, gross, config["validation"], test, symbols=config.get("symbols"))
        info = forecast.Predictor(folder, venue, digest).meta
        result = dict(coverage=coverage, manifest=info)
    elif stage == "evaluate":
        model = forecast.Predictor(folder, venue, model_digest)
        if model.meta["test"] != test or model.meta["validation"] != config["validation"]:
            raise ValueError("Wrong chronological split")
        if test[:7] not in config["months"] or (venue == "FX" and config["months"][0] != test[:7]):
            raise ValueError("Missing or overlapping test months")
        if venue != "FX":
            control = config["control"]
            names = config["symbols"]
            if (
                not set(control).issubset(names)
                or len(set(control)) != len(control)
                or forecast.control_digest({s: names[s] for s in control}) != model.meta["control_digest"]
            ):
                raise ValueError("Changed control mapping")
        digest = model_digest
        result = study.evaluate(config, model)
    else:
        raise ValueError("Unknown stage")
    result.update(
        schema=forecast.SCHEMA,
        venue=venue,
        stage=stage,
        inputs=expected,
        manifest_digest=digest,
        diagnostic_only=True,
        order_authority=False,
    )
    payload = json.dumps(result, allow_nan=False, indent=2).encode()
    with output.open("xb") as stream:
        stream.write(payload)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["fit", "evaluate"])
    parser.add_argument("config", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model-digest")
    a = parser.parse_args()
    print(run(a.stage, a.config, a.sha256, a.folder, a.output, a.model_digest))


if __name__ == "__main__":
    main()
