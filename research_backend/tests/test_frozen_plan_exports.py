"""Pre-trade ZIPs must account for the chart and every selected revision."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import pytest
from research_backend.app import db, domain
from test_mt5_recorded_cutoff import CLOSE, KNOWN, REF, SNAP, iso, png_bytes, receipt, row, snapshot


def capture(client, at, ref):
    r = client.post(SNAP, json=snapshot(at, ref))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def export(client, plan, sid=None, bound=None, ref=None):
    r = client.post("/api/trades", json=plan | dict(timeframe="M1", snapshot_id=sid,
                    knowledge_cutoff_utc=iso(bound) if bound else None, signal_reference=ref))
    assert r.status_code == 201, r.text
    return client.post("/api/ai/exports/" + r.json()["id"])


def rejected(r):
    assert r.status_code == 422, r.text
    assert not db.rows("SELECT * FROM ai_packages")
    assert not list(domain.EXPORT_DIR.iterdir())


@pytest.mark.parametrize("chart,chart_ref,bound,plan_ref", [
    (KNOWN, REF, CLOSE+1, None), (CLOSE+1, None, None, REF),
    (KNOWN, None, CLOSE, None), (None, REF, KNOWN, None)])
def test_outside_decision(client, plan, chart, chart_ref, bound, plan_ref):
    row(receipt())
    rejected(export(client, plan, capture(client, chart, chart_ref), bound, plan_ref))


@pytest.mark.parametrize("revision", ["SMT_INVALIDATED","SMT_SOURCE_CORRECTED"])
def test_two_revisions(client, plan, revision):
    e = receipt()
    row(e)
    revised = REF | dict(status=revision)
    later = KNOWN+90
    late = e | dict(status=revision, observed_at_utc=later,
           transitions=[*e["transitions"], dict(status=revision, time=later if revision.endswith("CORRECTED") else later+7200)])
    if revision.endswith("CORRECTED"):
        late["source_correction"] = dict(previous_status=e["status"], observed_at=later, changes=[])
        with db.transaction() as cx:
            cx.execute("INSERT INTO smt_source_corrections VALUES(?,?,?,?)",(e["event_key"], "fixture", later, json.dumps(late)))
    else:
        row(late)
    rejected(export(client, plan, capture(client, KNOWN, REF), later, revised))
    sid = capture(client, later, revised)
    r = export(client, plan, sid, later, REF)
    check_zip(client, r, sid, later, ["SMT_CONFIRMED",revision])


def check_zip(client, r, sid, at, statuses):
    assert r.status_code == 201, r.text
    raw = client.get(r.json()["download_url"].removeprefix("/research")).content
    with ZipFile(BytesIO(raw)) as z:
        meta = json.loads(z.read("data/chart_metadata.json"))
        assert meta["cutoff"] == at and z.read("data/chart.png") == png_bytes()
        assert client.get(SNAP+"/"+sid+"/image").content == z.read("data/chart.png")
        manifest = json.loads(z.read("manifest.json"))
        assert "SIGNAL" in manifest["evidence_refs"]
        assert manifest["knowledge_cutoff_utc"] == iso(at)
        assert manifest["generated_at"] > iso(at)
        signals = [n for n in z.namelist() if n.startswith("data/signal") and n.endswith(".json")]
        assert sorted(json.loads(z.read(n))["status"] for n in signals) == sorted(statuses)
        for n in z.namelist():
            if n != "manifest.json":
                assert sha256(z.read(n)).hexdigest() == manifest["evidence_snapshot"]["components_sha256"][n]


def test_snapshot_only_equality(client, plan):
    row(receipt())
    sid = capture(client, KNOWN, REF)
    check_zip(client, export(client, plan, sid, KNOWN), sid, KNOWN, ["SMT_CONFIRMED"])


def test_missing_snapshot_revision_proof(client, plan):
    e = receipt()
    for k in ("alert_recorded_at","observed_at_utc"):
        e.pop(k)
    row(e)
    sid = capture(client, None, REF)
    rejected(export(client, plan, sid))


def test_legacy_chart_cannot_attest_earlier_plan(client, plan):
    row(receipt())
    body = client.post(SNAP,json=snapshot(KNOWN,REF)).json()
    del body["id"],body["cutoff_domain"]
    raw = json.dumps(body,sort_keys=True,separators=(",",":"))
    sid = sha256(raw.encode()+png_bytes()).hexdigest()
    with db.transaction() as cx:
        cx.execute("INSERT INTO chart_snapshots VALUES(?,?,?,?)",(sid,raw,png_bytes(),iso(KNOWN)))
    rejected(export(client, plan, sid, KNOWN))


def test_missing_selected_transition(client, plan):
    e = receipt()
    e["transitions"] = e["transitions"][:-1]
    # Immutable legacy payload indexed as confirmed but without the transition.
    with db.transaction() as cx:
        cx.execute("INSERT INTO smt_event_history VALUES(?,?,?,?,?)",
                   (e["event_key"], "fixture", "SMT_CONFIRMED", CLOSE+7200, json.dumps(e)))
    rejected(export(client, plan, ref=REF))


@pytest.mark.parametrize("extra", [{"chart_evidence_through": KNOWN+1},
                                   {"lanes": [{"latest_bar_available_at": KNOWN+1}]}])
def test_chart_includes_later_evidence(client, plan, extra):
    # Old chart metadata remains immutable even when its plotted data exceeds its caption.
    body = client.post(SNAP, json=snapshot(KNOWN, None)).json()
    del body["id"]
    raw = json.dumps(body | extra, sort_keys=True, separators=(",",":"))
    sid = sha256(raw.encode()+png_bytes()).hexdigest()
    with db.transaction() as cx:
        cx.execute("INSERT INTO chart_snapshots VALUES(?,?,?,?)",(sid,raw,png_bytes(),iso(KNOWN)))
    rejected(export(client, plan, sid, KNOWN))
