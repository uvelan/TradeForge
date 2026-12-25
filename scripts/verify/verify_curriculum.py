"""Verify shipped public lessons against their sources and run the domain and link checks offline."""
import argparse
from graphlib import TopologicalSorter
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .verify_changes import allocate_ports,environment

ROOT = Path(__file__).resolve().parents[2]
CASES = ["method_lessons","method_catalog","method_notes","curriculum","indicator_lessons",
         "indicator_demo","strategy_lessons","topic_lessons","reason_lessons","practice","practice_cases","practice_live"]


def inspect(render=False):
    # Load native extensions before the generator restores its isolated import table.
    from research_backend.app import curriculum as c, method_catalog as library
    from ..build_method_index import generate
    actual = json.loads(json.dumps(list(generate())))
    expected = [json.loads(line) for line in library.INDEX.read_text(encoding="utf-8").splitlines()]
    stale = []
    if actual!=expected:
        original = {r["id"]:r for r in expected[1:]}
        current = {r["id"]:r for r in actual[1:]}
        for key in sorted(original.keys()|current.keys()):
            row = current.get(key,original.get(key))
            source = row["source"]
            if (current.get(key)!=original.get(key) or
                    expected[0]["sources"].get(source)!=actual[0]["sources"].get(source)):
                stale.append(key)
        if not stale:
            stale.append("inventory-header-or-order")
    result = c.coverage()
    holes = {r["id"]:r["missing"] for r in result["rows"] if r["missing"]}
    graph = {r["id"]:library.lesson(r["id"])["prerequisites"] for r in result["rows"]}
    for key in sorted(set(TopologicalSorter(graph).static_order())-graph.keys()):
        holes.setdefault(key,[]).append("prerequisite")
    if render and not (holes or stale):
        body = dict(digest=result["digest"],rows={key:library.detail(key) for key in graph})
        browser = subprocess.run(["node","scripts/verify-journal-links.mjs"],cwd=ROOT/"frontend",
                                 input=json.dumps(body),text=True,encoding="utf-8",stdout=subprocess.PIPE,check=True)
        check = json.loads(browser.stdout)
        if check["digest"]!=result["digest"] or check["passed"]!=len(graph) or check["errors"]:
            raise ValueError("Incomplete public lesson walkthrough")
        result["rendered"] = check["passed"]
        result["aliases"] = check["aliases"]
    return dict({k:v for k,v in result.items() if k!="rows"},stale=stale,holes=holes,
                screens={r["id"]:dict(revision=r["revision"],link=r["link"],observation="")
                         for r in result["rows"] if r["screen_review"]})


def pending(screens,review):
    """Credit only explicit, nonempty walkthrough notes against matching versions."""
    if type(review) is not dict or review.keys()-screens.keys():
        raise ValueError("Unrecognized screen review")
    missing = []
    for key,item in screens.items():
        row = review.get(key)
        if (type(row) is not dict or row.get("revision")!=item["revision"] or
                row.get("link")!=item["link"] or type(row.get("observation")) is not str or
                not row["observation"].strip()):
            missing.append(key)
    return missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release",action="store_true",help="Also fail on outstanding rendered-screen checks")
    parser.add_argument("--render",action="store_true",help="Render all public revision links in Chromium")
    parser.add_argument("--template",type=Path,help="Create a fresh private screen walkthrough checklist")
    parser.add_argument("--review",type=Path,help="Local completed checklist, never sent to the server")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="tf-curriculum-") as folder:
        tmp = Path(folder)
        env = environment(tmp,allocate_ports(1)[0])
        env["LOCALAPPDATA"] = folder
        result = subprocess.run([sys.executable,"-B","-c",
            "import json,sys;from scripts.verify_curriculum import inspect;"
            "print(json.dumps(inspect(render=sys.argv[1]=='yes')))",
            "yes" if args.render or args.release else "no"],
            cwd=ROOT,env=env,stdout=subprocess.PIPE,text=True)
        if result.returncode:
            print("Unable to build curriculum report",file=sys.stderr)
            return 1
        report = json.loads(result.stdout)
        if report["holes"] or report["stale"]:
            print(json.dumps(dict(holes=report["holes"],stale=report["stale"])))
            return 1
        for cmd in (["node","--test","frontend/scripts/journal-controls.test.mjs"],
                    [sys.executable,"-B","-m","pytest","-q","--tb=short",
                     *["research_backend/tests/test_"+name+".py" for name in CASES]]):
            if subprocess.run(cmd,cwd=ROOT,env=env).returncode:
                return 1
    screens = report.pop("screens")
    if args.template:
        with args.template.open("x",encoding="utf-8") as stream:
            json.dump(screens,stream,indent=2,sort_keys=True)
    missing = pending(screens,json.loads(args.review.read_text(encoding="utf-8")) if args.review else {})
    print(json.dumps(dict(report,pending_screen_reviews=len(missing)),sort_keys=True))
    if args.release and missing:
        print(json.dumps(dict(rendered_screen_review=missing)))
        return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
