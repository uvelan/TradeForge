"""Reconstruct decision-time inputs from broker archives without reading future outcomes into detection."""
from collections import Counter
from datetime import date
import json

from research_backend.app import db, midnight_history
from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_market import session_for
from research_backend.app.midnight_routes import market_for
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_learning import FEATURES, FEEDS, canonical, require


def verify():
    rules = rules_for("adaptive")
    totals = Counter()
    with db.transaction() as conn:
        available = {p["id"]:(p,cal) for p,cal in midnight_history.local_runs() if p["workflow"]=="adaptive"}
        runs = conn.execute("SELECT run_id,feed FROM midnight_learning_runs WHERE workflow='adaptive'").fetchall()
        require({r["feed"] for r in runs}==set(FEEDS.values()), "Missing broker studies")
        for run, feed in runs:
            pin, calendar = available[run]
            root = midnight_history.archive_for(pin)
            for symbol in rules["pairs"]:
                market = market_for(root,symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
                # Cover every admitted setup, the development day, the named paths and collisions.
                rows = conn.execute("""SELECT day,decision,case_id,features,state FROM midnight_observations
                    JOIN midnight_outcomes USING(run_id,case_id) WHERE run_id=? AND symbol=?
                    AND (state!='rejected' OR day=? OR pattern NOT IN ('retest','range_reversal')
                         OR json_array_length(features,'$.paths')>1) ORDER BY day,decision""",
                    (run,symbol,rules["reference"]))
                for row in rows:
                    day = date.fromisoformat(row["day"])
                    quotes,minutes,prev = session_for(market,day,"adaptive")
                    cases,_ = detect(symbol,day,minutes,quotes,prev,rules["variants"]["adaptive"],
                                     rules,"adaptive",row["decision"],calendar)
                    case, = [c for c in cases if c["id"]==row["case_id"]]
                    features = canonical({k:case[k] for k in FEATURES if k in case})
                    require(features==row["features"], "Decision evidence changed for "+case["id"])
                    expected = "rejected" if row["state"]=="rejected" else "qualified"
                    require(case["events"][-1]["state"]==expected, "Admission changed for "+case["id"])
                    totals[feed,symbol,row["state"]] += 1
    return totals


if __name__=="__main__":
    counts = verify()
    print(json.dumps([dict(feed=f,symbol=s,state=t,count=n) for (f,s,t),n in sorted(counts.items())],indent=2))
