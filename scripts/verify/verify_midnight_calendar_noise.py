"""Verify exact saved calendar replays in an isolated API before/after restart."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from urllib.parse import parse_qs, urlsplit

from scripts.midnight_strategy_fixture import write_fixture
from scripts.verify_midnight_operator import server
from scripts.verify_saved_midnight import API, ROOT, checked, digest


def replay(client, locator):
    p = {k: v[0] for k, v in parse_qs(urlsplit(locator).query).items()}
    return client.get(f"{API}/{p['strategy']}/midnight-runs/{p['strategy_run']}/replay",
                      params={"case": p["case"], "at": p["at"]})


def capture(response, cid):
    receipt = {"status": response.status_code, "response_sha256": sha256(response.content).hexdigest()}
    if response.is_error:
        return receipt | {"detail": response.json()["detail"]}
    f = response.json()
    c = next(c for c in f["cases"] if c["id"] == cid)
    return receipt | {"run_id": f["strategy_run_id"], "cutoff": f["cutoff"], "calendar_sha256": f["run"]["calendar_sha256"],
                      "case_id": cid, "case_sha256": digest(c), "gates_sha256": digest(c.get("gates")),
                      "candles": len(f["candles"]), "candles_sha256": digest(f["candles"])}


def counts(root):
    tables = ("trades", "journal_entries", "plan_paper_events", "midnight_operator_decisions", "strategy_midnight_runs")
    with closing(sqlite3.connect(root / "research/tradeforge.sqlite3")) as db:
        return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}


def probe(args, root):
    repo = args.repo.resolve()
    fixture = args.dataset == "fixture"
    cid, cutoff = ("46784a119dd5b99fd057", 1780899120) if fixture else ("9943bf8fd1e2e68f4cf1", 1780900560)
    quote_dir = root / "quotes" if fixture else args.quotes.resolve()
    manifest = write_fixture(quote_dir) if fixture else repo / "docs/midnight-fvg/manifest.json"
    os.environ["TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST"] = str(manifest)
    archive = root / "calendars"
    archive.mkdir()
    os.environ["TRADEFORGE_MIDNIGHT_CALENDARS"] = str(archive)
    default = archive / "ff-weekly.json"
    original = (repo / "docs/midnight-fvg/v2/calendars" / default.name).read_bytes()
    default.write_bytes(original)
    retained = archive / "retained-A.json"
    noisy = archive / "00-unrelated.json"
    result = {"implementation": subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
              "dataset": args.dataset, "quote_manifest_sha256": sha256(manifest.read_bytes()).hexdigest()}
    with server(repo, quote_dir, root) as cli:
        template = next(v["definition"] for v in checked(cli.get(API + "/templates")) if v["id"] == "midnight-fvg")
        strategy = checked(cli.post(API, json=template))
        path = f"{API}/{strategy['strategy_id']}/midnight-runs"
        session = {"day": "2026-06-08", "symbol": "GBPUSD", "version": 1}
        run = checked(cli.post(path, json=session))
        case = next(c for c in run["cases"] if c["id"] == cid)
        link = case["strategy_replay"]
        result.update(link=link, pin=run["input_pin"], first=capture(replay(cli, link), cid))
        assert result["first"]["status"] == 200 and result["first"]["cutoff"] == cutoff
        ref = {"case_id": cid, "run_id": run["run_id"], "at": cutoff}
        draft = cli.get("/research/api/midnight-strategy-plan/draft", params=ref)
        if fixture:
            plan = checked(cli.post("/research/api/trades", json=checked(draft)["plan"]))
            tid = plan["id"]
            result["trade_id"] = tid
        else:
            assert draft.status_code == 409 and case["plan"]["risk"] == 44 and case["plan"]["entry"]-case["plan"]["target"] == 18
            result["rejected_plan"] = {"status": draft.status_code, "risk_points": 44, "reward_points": 18}
        control = {k: v for k, v in template.items() if k not in ("input_pin", "effective_configuration")}
        absent = checked(cli.post(API, json=control | {"calendar_mode": "absent"}))
        control_path = f"{API}/{absent['strategy_id']}/midnight-runs"
        control_run = checked(cli.post(control_path, json=session))
        assert control_run["input_pin"]["calendar_sha256"] is None
        control_link = control_run["cases"][0]["strategy_replay"]
        result["before_reads"] = counts(root)
        noisy.write_bytes(b'{"schema":0}')
        result["noisy"] = capture(replay(cli, link), cid)
        if args.expect == "before":
            assert result["noisy"]["status"] == 409 and "Unknown calendar schema" in result["noisy"]["detail"]
            assert counts(root) == result["before_reads"]
            return result | {"after_reads": counts(root)}
        assert result["noisy"] == result["first"]
    default.rename(retained)
    default.write_bytes(json.dumps(json.loads(original) | {"taxonomy": "Valid alternate calendar B"}).encode())
    (archive / "01-malformed.json").write_bytes(b'{')
    result["default_B_sha256"] = sha256(default.read_bytes()).hexdigest()
    with server(repo, quote_dir, root) as cli:
        result["after_restart"] = capture(replay(cli, link), cid)
        assert result["after_restart"] == result["first"]
        if fixture:
            plan_link = checked(cli.get("/research/api/trades/" + tid))["strategy_evidence"]["replay"]
            result["from_plan"] = capture(replay(cli, plan_link), cid)
            assert plan_link == link and result["from_plan"] == result["first"]
        control_frame = checked(replay(cli, control_link))
        result["absent_pin"] = control_frame["run"]
        assert result["absent_pin"] == control_run["input_pin"]
        retained.write_bytes(original + b"\n")
        result["changed"] = capture(replay(cli, link), cid)
        retained.unlink()
        result["missing"] = capture(replay(cli, link), cid)
        assert result["changed"]["status"] == result["missing"]["status"] == 409
        assert counts(root) == result["before_reads"]
        result["after_reads"] = counts(root)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, default=ROOT)
    cli.add_argument("--dataset", choices=("historical", "fixture"), required=True)
    cli.add_argument("--quotes", type=Path)
    cli.add_argument("--expect", choices=("before", "after"), required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if args.dataset == "historical" and not args.quotes:
        cli.error("--quotes is required for historical verification")
    with tempfile.TemporaryDirectory(prefix="tf-calendar-noise-") as tmp:
        evidence = probe(args, Path(tmp))
    args.out.write_bytes((json.dumps(evidence, indent=2) + "\n").encode())
