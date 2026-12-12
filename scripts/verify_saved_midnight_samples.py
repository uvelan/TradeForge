"""Check the three June 12 drawings and the documented exit dispute through persisted strategy runs."""
import argparse
from pathlib import Path
import json

from scripts.verify_midnight_operator import server
from scripts.verify_saved_midnight import API, ROOT, checked, read_lines, write_json


def check(cli, parity, mode):
    folder = ROOT / "docs/midnight-fvg/v2/june-12-originals"
    results = json.loads((parity / "parity.json").read_bytes())["results"]
    sample = results[mode + "-approved"]
    runids = {(s, day): rid for s,day,rid,_ in read_lines(parity / (mode+"-approved-sessions.jsonl"))}
    def replay(symbol, day):
        return f"{API}/{sample['strategy_id']}/midnight-runs/{runids[symbol,day]}"
    if mode == "baseline":
        cid = "766437cb803737321849"
        day = dispute_day(cid)
        case = next(c for c in checked(cli.get(replay("AUDUSD",day)))["cases"] if c["id"] == cid)
        event = next(e for e in case["events"] if e["state"] == "closed")
        from research_backend.app.midnight_market import stamp
        from datetime import date
        delay = event["ms"] - stamp(date.fromisoformat(day), 5)*1000
        assert delay == 5092 and case["split"] == "development"
        return {"case":cid,"strategy_replay":case["strategy_replay"],"delay_ms":delay,"exit":event,
                "interpretation":"The frozen ledger includes the time exit. Applying a five-second deadline leaves it unresolved."}
    original_checks = []
    for file in sorted(folder.glob("*.json")):
        original = json.loads(file.read_bytes())
        for frozen in original["cases"]:
            cid = frozen["id"]
            symbol = frozen["replay"].split("midnight=")[1][:6]
            path = replay(symbol, "2026-06-12")
            at = frozen["events"][-1]["at"]
            frame = checked(cli.get(path+"/replay",params={"at":at,"case":cid}))
            c = next(x for x in frame["cases"] if x["id"] == cid)
            assert c["first_blocker"] == frozen["first_blocker"] and c["gates"] == frozen["gates"]
            assert frame["candles"][-1] == frozen["candle"]
            original_checks.append(dict(drawing=file.stem,case_id=cid,replay=c["strategy_replay"],cutoff=at,
                                        candle=frame["candles"][-1],gates=c["gates"],first_blocker=c["first_blocker"]))
    return original_checks


def dispute_day(cid):
    ledger = ROOT / "docs/midnight-fvg/v2/approved/candidates.jsonl"
    return next(c["day"] for c in read_lines(ledger) if c["id"] == cid)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("data","storage","parity","out"):
        p.add_argument("--"+key, type=Path,required=True)
    a=p.parse_args()
    with server(ROOT,a.data.resolve(),a.storage.resolve()) as client:
        write_json(a.out,dict(june12=check(client,a.parity,"strict"),development_exit=check(client,a.parity,"baseline")))
