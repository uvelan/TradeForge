"""Report execution, cancellation and probability accuracy on phase 5 controls."""
import argparse
import json
from pathlib import Path
from statistics import fmean

from scripts.midnight_learning import FEEDS
from scripts.midnight_walk_report import metrics,save


def report(root):
    scores={"clean":[],"fill":[]}
    summary,decisions=[],[]
    for broker in FEEDS:
        folder=root/broker
        receipt=json.loads((folder/"receipt.json").read_bytes())
        data=[json.loads(line) for line in (folder/"sessions.jsonl").read_bytes().splitlines()]
        ticks={}
        total=0
        for line in (folder/"windows.jsonl").read_bytes().splitlines():
            symbol,d,part,obs=json.loads(line)
            total+=len(obs)
            if d>="2021-01-01":
                ticks[symbol,d]={o[0]:o[-1] for o in obs}
        print(broker,total,receipt["quality"]["extra_ticks"])
        for pair in ("AUDUSD","GBPUSD"):
            rows=[r for r in data if r["symbol"]==pair]
            for policy in ("baseline","filtered","learned","execution"):
                summary.append(dict(broker=broker,pair=pair,policy=policy,
                                    **metrics([c for r in rows for c in r[policy]])))
            for r in rows:
                for control,c in zip(r["learned"],r["execution"],strict=True):
                    f=c["quality"]
                    if f is None:
                        continue
                    t=c["decision"]
                    outcome=ticks[pair,r["day"]].get(t)
                    for label,actual in (("fill",control["state"]=="closed"),
                                          ("clean",outcome=="clean")):
                        prediction=f[label+"_probability"]
                        if prediction is not None and not r["example"] and (label=="fill" or outcome):
                            scores[label].append(((prediction-int(actual))**2,(f["prior_"+label]-int(actual))**2))
                    url=(f"/?midnight={pair}/{r['day']}/adaptive&policy=execution&case={c['case']}"
                         f"&at={t}&run={receipt['pin']['id']}")
                    decisions.append(dict(broker=broker,pair=pair,day=r["day"],example=r["example"],
                        quote_probability=f["clean_probability"],quote_actual=outcome,
                        fill_probability=f["fill_probability"],veto=f["veto"],control=control["state"],
                        original_reason=control["reason"],original_r=control["net_r"],result=c["state"],
                        result_r=c["net_r"],replay=url))
    save(root/"summary.csv",summary)
    save(root/"predictions.csv",decisions)
    for label,pairs in scores.items():
        print(label,len(pairs),[round(fmean(x),6) for x in zip(*pairs)])
    for row in summary:
        if row["policy"]=="execution":
            print(*row.values())
    print("vetoes",[(r["day"],r["original_reason"],r["original_r"]) for r in decisions if r["veto"]])
    print(next(r["replay"] for r in decisions if r["veto"]))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    report(parser.parse_args().directory)
