"""Reconcile every v1 session and candidate against the v2 absent-calendar control."""
import argparse
import json
from collections import Counter
from pathlib import Path


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def differences(old, new, prefix=""):
    if isinstance(old, dict) and isinstance(new, dict):
        for key, value in old.items():
            yield from differences(value, new.get(key), f"{prefix}/{key}")
    elif isinstance(old, list) and isinstance(new, list) and len(old)==len(new):
        for n, (a, b) in enumerate(zip(old, new)):
            yield from differences(a, b, f"{prefix}/{n}")
    elif prefix == "/replay" and isinstance(new, str) and new.split("&run=")[0] == old:
        return
    elif old != new:
        yield prefix


def verify(old, control, approved, output):
    mismatches = Counter()
    checked = {}
    for name, key in (("sessions","session"), ("candidates","id")):
        originals = rows(old/(name+".jsonl"))
        measured = {r[key]:r for r in rows(control/(name+".jsonl"))}
        assert len(measured)==len(originals)
        for row in originals:
            mismatches.update(differences(row, measured[row[key]]))
        checked[name] = len(originals)
    assert not mismatches, mismatches
    before, after = (rows(d/"candidates.jsonl") for d in (control, approved))
    control_base = {c["id"]:c for c in before if c["variant"]=="baseline"}
    approved_base = {c["id"]:c for c in after if c["variant"]=="baseline"}
    assert control_base.keys() == approved_base.keys()
    for case_id, c in control_base.items():
        other = approved_base[case_id]
        assert {k:v for k,v in c.items() if k not in {"run_id","replay","source_session_id"}} == {
            k:v for k,v in other.items() if k not in {"run_id","replay","source_session_id"}}, case_id
    strict_unknown = sum(c["variant"]=="strict" and c["first_blocker"]=="UNKNOWN_CALENDAR" for c in before)
    states = Counter(e["state"] for c in control_base.values() for e in c["events"])
    held_out = [e["net_R"] for c in control_base.values() if c["split"]=="holdout" for e in c["events"] if e["state"]=="closed"]
    assert (states["order"], states["closed"], len(held_out), round(sum(held_out),5), strict_unknown) == (110,93,28,-1.03474,1895)
    result = dict(original_records_verified=checked, v1_field_mismatches=dict(mismatches),
                  baseline_cases_identical_between_v2_runs=len(control_base), control_baseline_orders=states["order"],
                  control_baseline_closed=states["closed"], control_holdout_closed=len(held_out),
                  control_holdout_net_R=sum(held_out),control_strict_unknown=strict_unknown)
    output.write_bytes((json.dumps(result,indent=2,sort_keys=True)+"\n").encode())


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("old","control","approved","output"):
        p.add_argument(key,type=Path)
    verify(**vars(p.parse_args()))
