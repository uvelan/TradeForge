"""Pinned warmup ticks and prequential execution labels for Midnight research."""
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app.midnight_history import comparison_feed
from research_backend.app.midnight_market import Market
from research_backend.app.midnight_quality import Quality, windows
from scripts.midnight_learning import canonical, require


class Study:
    def __init__(self, out, feed, cfg, rules, first):
        self.out = out
        self.cfg = cfg
        self.reference = rules["reference"]
        folder = out.parent/"warmup"/out.name
        raw = (folder/"manifest.json").read_bytes()
        manifest = json.loads(raw)
        require(comparison_feed(manifest)==feed, "Wrong warmup feed")
        self.folder,self.manifest,self.first = folder,manifest,first
        self.file=(out/"windows.jsonl").open("xb")
        self.sources=dict(warmup_sha256=sha256(raw).hexdigest(), extra_ticks=0,
                          policy_sha256=sha256(Path("research_backend/app/midnight_quality.py").read_bytes()).hexdigest())

    def start(self,market):
        self.model=Quality()
        self.symbol=market.symbol
        supplement=Market(self.folder,self.manifest,self.symbol)
        day=date(2020,12,1)
        while day<self.first:
            if day.weekday()<5:
                extra = str(day) not in market.parts
                source = supplement if extra else market
                quotes,_ = source.load(day)
                if extra:
                    self.sources["extra_ticks"]+=len(quotes)
                self.finish(quotes,day,source.parts[str(day)],[],[])
            day+=timedelta(days=1)

    def finish(self,q,day,part,control,policy):
        rows=list(windows(q,day,self.cfg))
        self.file.write((canonical([self.symbol,str(day),part.get("sha256"),rows])+"\n").encode())
        if str(day)==self.reference:
            return
        for row in rows:
            self.model.observe(row[1],row[-1])
        for orig,case in zip(control,policy,strict=True):
            require(orig["id"]==case["id"] and orig["plan"]==case["plan"],"Changed execution plan")
            if "quality" not in case:
                require(orig["events"]==case["events"] and orig["events"][-1]["state"]=="rejected",
                        "Reactivated rejected setup")
                continue
            if any(e["state"]=="order" for e in orig["events"]) and orig["events"][-1]["state"] in ("closed","unfilled"):
                self.model.attempts.append((case["quality"]["coords"],int(orig["events"][-1]["state"]=="closed")))

    def receipt(self):
        self.file.close()
        return dict(**self.sources, windows_sha256=sha256((self.out/"windows.jsonl").read_bytes()).hexdigest())
