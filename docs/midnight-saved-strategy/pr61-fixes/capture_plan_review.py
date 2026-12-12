"""Capture PR 61 findings 2 and 5 from a clean Git revision through localhost HTTP."""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def capture(revision, out):
    root = Path(__file__).resolve().parents[3]
    git = ["git", "-C", str(root)]
    sha = subprocess.check_output([*git, "rev-parse", revision + "^{commit}"], text=True).strip()
    paths = ["research_backend/app", "tradeforge", "scripts", "docs/midnight-fvg/manifest.json",
             "docs/midnight-fvg/v2/calendars/ff-weekly.json"]
    with tempfile.TemporaryDirectory(prefix="tf-plan-review-") as tmp:
        tmp = Path(tmp)
        repo = tmp / "source"
        archive = subprocess.check_output([*git, "archive", "--format=zip", sha, *paths])
        with ZipFile(BytesIO(archive)) as files:
            files.extractall(repo)
        sys.path.insert(0, str(repo))
        from scripts.midnight_strategy_fixture import write_fixture
        from scripts.verify_midnight_operator import server

        storage = tmp / "state"
        storage.mkdir()
        quotes = tmp / "fixture"
        manifest = write_fixture(quotes)
        os.environ["TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST"] = str(manifest)
        route = "/research/api/strategies/v1"
        operator = "先に確認 — vérifier · मूल्य €"
        with server(repo, quotes, storage) as http:
            def post(path, body):
                return http.post(path, json=body).raise_for_status().json()
            def get(path, params=None):
                return http.get(path, params=params).raise_for_status()

            definition = next(t["definition"] for t in get(route + "/templates").json() if t["id"] == "midnight-fvg")
            saved = post(route, definition)
            path = f'{route}/{saved["strategy_id"]}/midnight-runs'
            session = post(path, {"version": 1, "symbol": "GBPUSD", "day": "2026-06-08"})
            ref = dict(at=1780899120, case_id="46784a119dd5b99fd057", run_id=session["run_id"])
            draft = get("/research/api/midnight-strategy-plan/draft", ref).json()
            trade = post("/research/api/trades", draft["plan"] | {"observation": operator})
            pkg = post("/research/api/ai/exports/" + trade["id"], {})
            with ZipFile(BytesIO(get(pkg["download_url"]).content)) as z:
                markdown = z.read("AI_CONTEXT.md").decode("utf-8")
                exported = json.loads(z.read("data/trade_plan.json"))
            note = post("/research/api/journal", {"kind": "CHART", "title": operator, "content": operator})
            journal = get("/research/api/journal/download").content.decode("utf-8").splitlines()
            document = dict(revision=sha, input="synthetic GBP/USD quotes; archived GBP/USD calendar",
                            input_pin=session["input_pin"], locator=ref, draft=draft,
                            package_id=pkg["package_id"], exported_title=markdown.splitlines()[0],
                            exported_event=next(line for line in markdown.splitlines() if "PLAN_CREATED" in line),
                            operator_input=operator, exported_observation=exported["observation"],
                            journal_title=journal[0], journal_heading=next(line for line in journal if note["id"] in line))
    out.write_bytes((json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("revision")
    args.add_argument("out", type=Path)
    opts = args.parse_args()
    capture(opts.revision, opts.out)
