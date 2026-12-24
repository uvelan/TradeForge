"""Recheck scored folds against saved model bytes and dated feature files."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from scripts.india_walk import ALL, LISTINGS, load_data, metrics
from scripts.india_validation import folds, select_config


def verify(venue, dataset, folder):
    report = json.loads((folder/"report.json").read_bytes())
    (x, net, day, symbols, minute), files = load_data(dataset, venue)
    if (report["venue"] != venue or report["promoted"] is not False
            or report["order_authority"] is not False or report["diagnostic_only"] is not True
            or report["source_sha256"] != [r["sha256"] for r in files]):
        raise ValueError("Unexpected model or dataset")
    with np.load(folder/"predictions.npz", allow_pickle=False) as saved:
        records = {k: saved[k] for k in saved.files}
    offset, rows, past = 0, [], []
    for period, (first, fit, valid, test) in zip([*report["folds"], report["final_audit"]], folds(day), strict=True):
        past.append(first)
        trials = [r for r in report["trials"] if r["fold"] in past]
        if (select_config(trials, past) != period["config_id"] or period["fold"] != first
                or not max(day[fit]) < min(day[valid]) <= max(day[valid]) < min(day[test])):
            raise ValueError("Model selection mismatch")
        chosen, = [r for r in trials if r["fold"] == first and r["config_id"] == period["config_id"]]
        if chosen["threshold"] != period["candidate"]["threshold"]:
            raise ValueError("Cutoff changed")
        path = folder/f"{first}.txt"
        if hashlib.sha256(path.read_bytes()).hexdigest() != period["model_sha256"]:
            raise ValueError("Model hash mismatch")
        model = lgb.Booster(model_file=str(path))
        if tuple(model.feature_name()) != ALL:
            raise ValueError("Feature mismatch")
        block = slice(offset, offset+int(test.sum()))
        offset = block.stop
        for key, field in (("symbol", symbols), ("day", day), ("minute", minute), ("net", net)):
            np.testing.assert_array_equal(records[key][block], field[test])
        pred = model.predict(x[test], num_threads=3)
        np.testing.assert_allclose(pred, records["candidate_score"][block], atol=1e-12, rtol=0)
        names = symbols[test]
        summary = dict(venue=venue, period=first, test_start=min(day[test]), test_end=max(day[test]),
                       split="final_audit" if first == "2026-10-01" else "walk_forward")
        for role in ("baseline", "candidate"):
            summary["config_id"] = "reference-0.9" if role == "baseline" else period["config_id"]
            # Independent chronological replay of the per-symbol cooldown.
            active = records[role][block]
            score = records[role+"_score"][block]
            last = {}
            dates, minutes = records["day"][block], records["minute"][block]
            for i in np.argsort(minutes, kind="stable"):
                key = names[i], dates[i]
                m = minutes[i]
                yes = score[i] >= period[role]["threshold"] and m >= last.get(key, -15) + 15
                if yes != active[i]:
                    raise ValueError("Selection mismatch")
                if yes:
                    last[key] = m
            y = net[test]
            total = metrics(y, active)
            if any(period[role][k] != v for k, v in total.items()):
                raise ValueError("Return mismatch")
            rows.append(dict(**summary, role=role, symbol="ALL", **total))
            for name in sorted(LISTINGS):
                rows.append(dict(**summary, role=role, symbol=name, **metrics(y, active & (names == name))))
    if any(len(arr) != offset for arr in records.values()):
        raise ValueError("Unexpected extra predictions")
    for role in ("candidate", "baseline"):
        if metrics(records["net"], records[role] & (records["day"] < "2026-10-01")) != report["walk_forward"][role]:
            raise ValueError("Walk-forward totals changed")
    print(venue, offset, "predictions reproduced", flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    rows = []
    for venue in ("NSE", "BSE"):
        rows.extend(verify(venue, args.dataset, args.results/venue))
    with (args.results/"walk-forward.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
