"""Compare all inventory policy IDs against recorded UI/validation/API values."""
import csv
import json
from pathlib import Path

out = Path(__file__).resolve().parent
receipt = json.loads((out / "receipt.json").read_text(encoding="utf8"))
inventory = out.parents[1] / "coordinator/inventory/inventory.csv"
prefix = "STRAT-POL."
with inventory.open(encoding="utf-8-sig", newline="") as stream:
    ids = [row["id"] for row in csv.DictReader(stream) if row["id"].startswith(prefix)]
cases = ["management", "scope-mt5", "scope-ask", "scope-context", "scope-trigger", "calendar-hours",
         "calendar-kind", "strict-compatible"]
assert len(ids) == 49 == len(set(ids))
rows = []
for full_id in ids:
    field = full_id.removeprefix(prefix)
    case, = [name for name in cases if field in receipt[name]["fields"]]
    evidence = receipt[case]
    observed = evidence["fields"][field]
    expected = observed["expected"]
    normalized = [expected] if field == "availability_modes" else expected
    assert evidence["validate"]["http"] == 200 and evidence["validate"]["body"]["valid"], full_id
    assert evidence["save"]["http"] == 201 and evidence["reopen"]["http"] == 200, full_id
    assert all(observed[key] == normalized for key in ("sent", "validated", "saved", "reopened")), full_id
    expected_control = True if field == "management.partial_exit" else str(expected)
    assert observed["reopenedControl"] == expected_control, (full_id, observed)
    rows.append({
        "id": full_id, "case": case, "coverage": "runtime exercised", "behavior": "pass",
        "observed_scope": "UI edit, validation, immutable draft save, fresh page and fetch",
        "expected": json.dumps(normalized), "validated": json.dumps(observed["validated"]),
        "saved": json.dumps(observed["saved"]), "reopened": json.dumps(observed["reopened"]),
        "reopened_control": observed["reopenedControl"],
        "evaluator_consumption": "pending",
        "consumption_reason": (
            "Strict recorded evaluation lacks matching recorded capture in this journey."
            if field == "availability_modes" else
            "Draft validation and persistence checked. No field-isolated ready evaluation or position outcome."
        ),
    })
assert receipt["invalid-dependencies"]["rejectedSave"]["http"] == 422
assert receipt["missing-price"]["save"]["http"] == 201
assert "trade_intent.entry.price" in [e["path"] for e in receipt["missing-price"]["readiness"]["body"]["errors"]]
with (out / "policy-settings.csv").open("w", encoding="utf8", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
print("49 confirmed authoring settings, 49 consumption checks pending. Invalid save returned 422.")
