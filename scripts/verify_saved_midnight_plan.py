"""Seed two isolated, reopenable review cases through the normal saved strategy and plan APIs."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from scripts.midnight_strategy_fixture import write_fixture
from scripts.verify_midnight_operator import server
from scripts.verify_saved_midnight import API, ROOT, business_counts, checked, write_json


@contextmanager
def fixture_manifest(path):
    key = "TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST"
    before = os.environ.get(key)
    if path:
        os.environ[key] = str(path)
    else:
        os.environ.pop(key, None)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = before


def run(args):
    fixture = args.mode == "fixture"
    storage = args.storage.resolve()
    storage.mkdir(parents=True, exist_ok=True)
    if any(storage.iterdir()):
        raise ValueError("Use a clean isolated directory for the two-process acceptance run")
    data = args.data.resolve() if not fixture else storage / "fixture-quotes"
    manifest = write_fixture(data) if fixture else None
    cid = "46784a119dd5b99fd057" if fixture else "9943bf8fd1e2e68f4cf1"
    at = 1780899120 if fixture else 1780900560
    proof = {"kind": args.mode, "symbol": "GBPUSD", "day": "2026-06-08", "case_id": cid, "cutoff": at}
    with fixture_manifest(manifest):
        with server(ROOT, data, storage) as cli:
            template = next(r["definition"] for r in checked(cli.get(API + "/templates")) if r["id"] == "midnight-fvg")
            saved = checked(cli.post(API, json=template))
            sid = saved["strategy_id"]
            path = f"{API}/{sid}/midnight-runs"
            query = {"symbol": "GBPUSD", "version": 1, "day": proof["day"]}
            result = checked(cli.post(path, json=query))
            rid = result["run_id"]
            assert checked(cli.post(path, json=query)) == result
            version2 = {k: v for k,v in saved["definition"].items() if k not in ("input_pin","effective_configuration")}
            version2.update(variant="baseline", calendar_mode="absent")
            revised = checked(cli.post(f"{API}/{sid}/revisions", json=dict(expected_version=1, definition=version2)))
            baseline = checked(cli.post(path, json={**query, "version": 2}))
            assert baseline["run_id"] != rid and baseline["variant"] == "baseline" and baseline["input_pin"]["calendar_sha256"] is None
            assert result["input_kind"] == args.mode
            case = next(c for c in result["cases"] if c["id"] == cid)
            assert case["decision"] == at
            params = dict(run_id=rid, case_id=cid, at=at)
            route = "/research/api/midnight-strategy-plan/draft"
            before = business_counts(storage)
            assert not any(before.values())
            draft = cli.get(route, params=params)
            if fixture:
                prefill = checked(draft)
                assert all(prefill["strategy_evidence"][k] == v for k,v in dict(entry=133040,stop=133105,target=132912).items())
                assert business_counts(storage) == before
                edited = {**prefill["plan"], "entry": "1.33039"}
                trade = checked(cli.post("/research/api/trades", json=edited))
                retry = checked(cli.post("/research/api/trades", json=edited))
                assert retry["id"] == trade["id"]
                proof.update(draft=prefill,trade_id=trade["id"])
            else:
                assert draft.status_code == 409 and case["first_blocker"] == "INSUFFICIENT_REWARD"
                assert case["plan"]["risk"] == 44 and case["plan"]["entry"]-case["plan"]["target"] == 18
                proof.update(plan_draft_status=draft.status_code, rejection=draft.json())
            after = business_counts(storage)
            assert after["trades"] == int(fixture) and not any(after[k] for k in after if k != "trades")
            proof.update(strategy_id=sid,version_id=saved["version_id"],run_id=rid,pin=result["input_pin"],
                         case=case, replay=case["strategy_replay"], writes_before=before,writes_after=after,
                         second_version_id=revised["version_id"],baseline_run_id=baseline["run_id"])
        # Fresh server process and fresh HTTP client against the same persisted database.
        with server(ROOT, data, storage) as cli:
            assert checked(cli.get(f"{API}/{sid}",params={"version":1}))["definition"] == saved["definition"]
            assert checked(cli.get(f"{API}/{sid}",params={"version":2}))["definition"] == revised["definition"]
            assert checked(cli.get(f"{path}/{rid}")) == result
            assert checked(cli.get(f"{path}/{baseline['run_id']}")) == baseline
            if fixture:
                persisted = checked(cli.get("/research/api/trades/" + trade["id"]))
                assert float(persisted["plan"]["entry"]) == 1.33039
                assert persisted["strategy_evidence"] == proof["draft"]["strategy_evidence"]
                assert persisted["strategy_evidence"]["replay"] == proof["replay"]
                proof["persisted_trade"] = persisted
            replay_url = f"{path}/{rid}/replay"
            query = parse_qs(urlsplit(proof["replay"]).query)
            assert query["strategy"] == [sid] and query["strategy_run"] == [rid] and query["version"] == ["1"]
            replay_proof = []
            for cutoff in (at, at-1, at):
                frame = checked(cli.get(replay_url,params={"at":cutoff,"case":cid}))
                assert frame["strategy_run_id"] == rid and frame["cutoff"] == cutoff
                assert all(c["available_at"] <= cutoff for c in frame["candles"])
                c = next((c for c in frame["cases"] if c["id"]==cid), {})
                assert bool(c.get("plan")) == (cutoff == at)
                assert all(e["at"] <= cutoff for e in c.get("events",[]))
                replay_proof.append(dict(cutoff=cutoff,case_events=c.get("events",[]),plan=c.get("plan"),
                                         last_candle=frame["candles"][-1]))
            assert business_counts(storage) == after
            proof["restart_and_rewind"] = replay_proof
    write_json(args.out, proof)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["historical", "fixture"], required=True)
    for key in ("storage","data","out"):
        parser.add_argument("--"+key, type=Path,required=True)
    run(parser.parse_args())
