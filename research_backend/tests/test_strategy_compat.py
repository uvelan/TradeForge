"""Synthetic strategy catalogue. No providers, operator data, user manifests or orders."""
from copy import deepcopy
import json
import re

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from research_backend.app import automation_template, db, lab_engine, method_catalog, strategy_compat as compat
from research_backend.app import strategy_midnight as midnight, strategy_routes as routes
from research_backend.app.markets import daily_workspace, providers, validation
from research_backend.app.markets.contracts import digest


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "isolated.sqlite3")
    db.initialize()
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected external input")
    for name in ("client","env","read"):
        monkeypatch.setattr(providers, name, forbidden)
    monkeypatch.setattr(midnight, "source_inputs", forbidden)
    app = FastAPI()
    app.include_router(compat.router)
    with TestClient(app) as client:
        yield client


URL = "/strategies/compatibility"


def test_builtin_matrix_has_resolvable_teaching_pins_and_no_authority(local):
    response = local.get(URL, params={"limit":100})
    assert response.status_code == 200
    matrix = response.json()
    assert matrix["order_authority"] is False and matrix["counts"]["saved"] == 0
    assert matrix["total"] == len(matrix["items"]) == matrix["counts"]["all"]
    assert matrix["counts"]["paper_eligible"] == 6
    assert len({row["id"] for row in matrix["items"]}) == len(matrix["items"])
    assert {row["family"] for row in matrix["items"] if row["state"]=="PAPER_ELIGIBLE"} == {
        "FX_GAP_V1", "CASH_TREND_V1"}
    assert {row["family"] for row in matrix["items"] if row["schema_version"]==3} == {
        "Midnight "+name for name in ("strict","baseline","sequential","external","context")}
    assert len([r for r in matrix["items"] if r["source_ref"].startswith("forex-lab/")]) == len(lab_engine.library())
    for row in matrix["items"]:
        assert all(row[k] for k in ("market","horizon","data_requirements","price_basis","calendar","warmup",
            "timeframes","decision_time","entry","invalidation","expiry","management","cost_model","resource_budget"))
        assert isinstance(row["peers"],list)
        assert row["order_authority"] is False and row["reasons"]
        assert method_catalog.lesson(row["lesson"])["id"] == row["lesson"]
        for key in ("id","configuration_digest","definition_digest","code_digest","contract_digest"):
            assert re.fullmatch("[a-f0-9]{64}",row[key]), (row["source_ref"],key)
        assert row["contract_digest"] == digest({k:v for k,v in row.items() if k!="contract_digest"})
    assert response.json() == local.get(URL, params={"limit":100}).json()
    for table in ("market_ticket","strategy_versions","daily_research","cash_rule","desk_report"):
        assert not db.rows("SELECT * FROM "+table)


def test_saved_graph_policies_archive_and_config_drift(local):
    raw = automation_template.starter()
    raw.update(name="Private model", description="do not expose this note")
    version = routes.create_version(routes.validated(raw))
    public = compat.compatibility(origin="SAVED")["items"][0]
    assert public["source_ref"] == version["version_id"] and public["title"]=="Private model"
    assert public["configuration_digest"] == version["configuration_fingerprint"]
    assert "Legacy MT5 forward simulation" in public["capabilities"]
    assert "Frozen archive evaluation" not in public["capabilities"]
    assert "do not expose" not in json.dumps(public)
    edited = deepcopy(raw)
    edited["instruments"]["primary"]["modeled_delay_seconds"] = 5
    routes.append(version["strategy_id"],1,routes.validated(edited))
    rows = compat.compatibility(origin="SAVED")["items"]
    assert rows[1]["state"]=="SUSPENDED" and not rows[1]["capabilities"]
    routes.append(version["strategy_id"],2)
    rows = compat.compatibility(origin="SAVED")["items"]
    assert len(rows)==3 and all(r["state"]=="RETIRED" and not r["capabilities"] for r in rows)
    assert rows[0]["id"]==public["id"] and rows[0]["contract_digest"] != public["contract_digest"]
    bad = routes.validated(raw) | {"configuration_fingerprint":"0"*64}
    routes.create_version(bad)
    assert compat.compatibility(state="SUSPENDED",origin="SAVED")["total"]==1


def test_rule_histories_do_not_mix_cash_daily_or_private_material(local):
    cfg = dict(capital=100000, risk=50, daily_loss=200, stop=30, reward=2, slots=4, slip=1,
               window=10, volume_pct=120, signal="TREND",
               structure=[dict(pattern="SMT",minutes=5,lookback=3,comparison="PEER")])
    for i in range(2):
        validation.save(validation.Save(venue="NSE", name="Paper trend", expected=i,
                                         rules=cfg | {"depth":bool(i)}))
    for i in range(2):
        daily_workspace.save_rules(daily_workspace.Rule(venue="FX",symbol="EURUSD",name="Daily trend",
                                   expected=i,rules={"slow":30+i}))
    daily_workspace.save_rules(daily_workspace.Rule(venue="BSE",symbol="ACME",name="https://private.invalid/key",
                               expected=0, rules={"method":"BREAKOUT"}))
    with db.transaction() as conn:
        conn.execute("INSERT INTO daily_research VALUES(?,?,?,?,?,?,?,?,?)",
                     ("hidden","FX","EURUSD","NOTE","private-note",1,"today","{}",None))
    response = local.get(URL, params=dict(origin="SAVED", market="INDIA", limit=2))
    first = response.json()
    assert first["total"]==3 and first["counts"]["saved"]==5
    cash, depth = first["items"]
    assert cash["peers"] == ["PEER"] and "M5" in cash["timeframes"]
    assert "Cash portfolio backtest" in cash["capabilities"]
    assert "Cash portfolio backtest" not in depth["capabilities"]
    later = local.get(URL, params=dict(origin="SAVED", market="INDIA", offset=2)).json()
    assert len(later["items"])==1 and later["items"][0]["family"]=="BREAKOUT"
    full = compat.compatibility(origin="SAVED")
    assert "private" not in json.dumps(full).lower()
    assert len({v["id"] for v in full["items"]})==5
    assert compat.compatibility(origin="SAVED",q="Daily trend")["total"]==2
    assert local.get(URL,params={"limit":101}).status_code==422


def test_schema_three_static_pin_and_draft_and_legacy_versions(local, monkeypatch):
    def fixture_inputs(mode, prior, variant):
        pin = midnight.calendars.inputs("a"*64,midnight.rules_digest(midnight.calendars.RULES_PATH,variant),
                                        None,rollover=True)
        return {},pin,None
    with monkeypatch.context() as patch:
        patch.setattr(midnight,"source_inputs",fixture_inputs)
        for variant in ("strict","baseline","sequential","external","context"):
            definition = midnight.midnight_template(variant) | dict(variant=variant,calendar_mode="absent")
            routes.create_version(routes.validated(definition))
        corrupt = routes.validated(definition)
        corrupt["definition"]["input_pin"]["quote_manifest_sha256"]="b"*64
        routes.create_version(corrupt)
    routes.create_version(routes.validated(routes.template("bullish")))
    routes.create_version(routes.validated(routes.template_v2("bearish")))
    rows = compat.compatibility(origin="SAVED")["items"]
    assert len(rows)==8
    assert len([r for r in rows if r["state"]=="SUSPENDED"])==3
    assert len([r for r in rows if r["schema_version"]==3 and r["state"]=="RESEARCH_ONLY"])==5
    assert all(r["state"]!="PAPER_ELIGIBLE" for r in rows)


def test_recorded_authority_and_tick_policy_are_separate_from_graph_validity(local):
    raw = automation_template.starter()
    raw["availability_modes"] = ["STRICT_RECORDED"]
    for phase in ("context","setup","trigger","invalidation"):
        raw[phase]["children"][0]["evidence"]["purpose"] = "STRICT_RECORDED"
    routes.create_version(routes.validated(raw))
    row, = compat.compatibility(origin="SAVED")["items"]
    assert row["state"] == "SUSPENDED" and not row["capabilities"]
    assert "attested" in row["reasons"][0]
    raw = automation_template.starter()
    raw["execution"]["commission_bps"] = 2
    routes.create_version(routes.validated(raw))
    modeled, = [r for r in compat.compatibility(origin="SAVED")["items"] if r["state"]=="RESEARCH_ONLY"]
    assert modeled["capabilities"] == ["Recording automation"]
    assert "Legacy MT5 forward simulation" not in modeled["capabilities"]


def test_cash_inert_and_manual_variants_and_sensitive_fee_reference(local):
    rules = dict(capital=100000, risk=50, daily_loss=200, stop=30, reward=2, slots=4, slip=1,
                 window=5, volume_pct=120, signal="TREND",
                 tariffs=[dict(venue="NSE",start="2025-01-01",end="2026-01-01",
                               reference="https://example.org/?key=confidential",brokerage=1,cap=1,exchange=1,
                               sebi=1,stamp=1,stt=1,gst=18)])
    for i in range(2):
        validation.save(validation.Save(venue="NSE", name="Bearer confidential", expected=i,
                                        rules=rules | {"manual_paper":bool(i)}))
    rows = compat.compatibility(origin="SAVED")["items"]
    assert rows[0]["state"]=="SUSPENDED" and "averages" in " ".join(rows[0]["reasons"])
    assert rows[1]["capabilities"]==["Manual cash simulation"]
    assert "confidential" not in json.dumps(rows) and "example.org" not in json.dumps(rows)


def test_all_pages_and_code_drift_and_invalid_rows_stay_visible(local, monkeypatch):
    with db.transaction() as conn:
        conn.executemany("INSERT INTO cash_rule VALUES(?,?,?,?,?,?)",
                         [(f"{i:064x}","NSE","confidential",i+1,"{}",1) for i in range(130)])
        conn.execute("INSERT INTO cash_rule VALUES(?,?,?,?,?,?)",
                     (b"confidential","NSE","confidential",131,b"invalid",1))
    first = compat.compatibility(origin="SAVED",limit=100)
    rest = compat.compatibility(origin="SAVED",offset=100)
    assert first["total"]==rest["total"]==131
    rows = first["items"]+rest["items"]
    assert len({r["id"] for r in rows})==131 and all(r["state"]=="SUSPENDED" for r in rows)
    assert "confidential" not in json.dumps(rows)
    codes = compat._codes()
    monkeypatch.setattr(compat, "_codes", lambda: dict(codes, baseline=None))
    assert not compat.compatibility(state="PAPER_ELIGIBLE")["items"]
    assert all(not r["capabilities"] for r in compat.compatibility(q="FX_GAP_V1")["items"])
