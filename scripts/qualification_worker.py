"""Child for the controlled four-slot workload. Uses stdin only and has no web or provider lifespan."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from time import perf_counter_ns

from .qualification_ledger import audit, require

SYMBOLS = ("EURUSD","GBPUSD","NSE","BSE")
POLICY = dict(win_target=1,max_attempts=3,retry_ms=0,min_rr_bps=15000,usd_cents=1_000_000,inr_paise=10_000_000)


def _offline(*args,**kwargs):
    raise RuntimeError("Provider calls forbidden")


def _check_profile():
    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve()
    require(root.name=="offline" and root.parent.name.startswith("tf-controlled-")
            and Path(os.environ["TRADEFORGE_DATA_DIR"]).resolve()==root/"research"
            and Path(os.environ["LOCALAPPDATA"]).resolve()==root.parent
            and (root.parent/"controlled-test").is_file())
    return root


def _books():
    from research_backend.app import db,paper_desk,paper_ledger
    results = []
    for name in (paper_desk.FX,paper_desk.CASH):
        account = paper_ledger.audit(name)
        with db.transaction() as conn:
            rows = conn.execute("SELECT id,kind,payload FROM desk_report WHERE kind=? ORDER BY rowid",
                                (paper_ledger.KIND+name,)).fetchall()
        results.append(audit(rows,account))
    return results


def _research():
    from research_backend.app import candidate_trials as trials, shadow_review,agent_rank,walk_review,paper_desk
    count = sum(trials.advance(name) for name in (paper_desk.FX,paper_desk.CASH))
    for work in (shadow_review.advance,agent_rank.advance,walk_review.advance):
        for _ in range(40):
            if not work():
                break
            count+=1
    return count


def _shadow_batch(sim):
    """Keep evaluating during the daily lock without allowing a second entry."""
    from research_backend.app import db,paper_cycle,paper_desk,paper_runtime,strategy_dispatch,evaluation_pool
    views = {}
    waiting = 0
    with db.transaction() as conn:
        conn.execute("BEGIN")
        data = paper_desk.settings(conn)
        for name in data["pools"]:
            book,config = paper_runtime._book(conn,name,data)
            book.owners = sim.owners
            for identity,slot in book.previous["slots"].items():
                view = paper_cycle._snapshot(book,config,dict(slot,pin=None),identity)
                if view["assessment"]["ready"] and not view.get("break"):
                    views[identity] = view
                elif (sim.now%60000<2000 and not view.get("break") and
                      view["assessment"]["reasons"] in (["WAIT_OVERLAP"],["WAIT_OVERLAP","WARMUP"])):
                    waiting+=1
                else:
                    raise ValueError("Missing required observation",sim.now%60000,view["assessment"]["reasons"],view.get("break"))
    if not views:
        return 0,waiting,0
    class MeasuredPool(evaluation_pool.Pool):
        peak = 0
        def _submit(self,*args,**kwargs):
            # Pool calls this under the scheduling condition before waking workers.
            accepted = super()._submit(*args,**kwargs)
            self.peak = max(self.peak,len(self._queue))
            return accepted
    pool = MeasuredPool(workers=2,capacity=16)
    try:
        batch = strategy_dispatch.validated(strategy_dispatch.configured(pool,views),views)
        require(len(batch["decisions"])==len(views) and all(
            row["members"][0]["status"] in ("SIGNAL","NO_SIGNAL") for row in batch["decisions"].values()))
        return len(views),waiting,pool.peak
    finally:
        pool.close()


def resident_kib():
    """Current resident set of this worker, excluding other desktop processes."""
    if os.name=="nt":
        import ctypes
        class Memory(ctypes.Structure):
            _fields_ = [("cb",ctypes.c_uint32),("faults",ctypes.c_uint32)]+[
                (k,ctypes.c_size_t) for k in ("peak","working","a","b","c","d","e","f")]
        info = Memory()
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(info),ctypes.sizeof(info)):
            return info.working//1024
    elif Path("/proc/self/status").is_file():
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return None


def _snapshot(sim):
    return {k:getattr(sim,k) for k in ("now","ids","groups","books","prices","owners")}


def _fault(sim,kind):
    from fastapi import HTTPException
    from research_backend.app import db,event_store,paper_runtime as runtime
    from research_backend.app.markets import stream_store
    if kind=="duplicate":
        try:
            stream_store.claim(sim.groups[0]["stream_id"],"2"*32)
        except HTTPException as exc:
            require(exc.status_code==409)
            return "OWNER_REJECTED"
    elif kind=="clock":
        sim.now-=10000
        try:
            runtime.tick(sim.owners)
        except Exception as exc:
            require("CLOCK_REVERSED" in str(exc))
            return "CLOCK_REJECTED"
        finally:
            sim.now+=10000
    elif kind=="disk":
        # Inject SQLITE_FULL on an isolated file. Never fill the host disk.
        with db.transaction() as conn:
            original = conn.execute("PRAGMA page_count").fetchone()[0]
            conn.execute(f"PRAGMA max_page_count={original}")
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("INSERT INTO desk_policy VALUES('qualification-disk',zeroblob(16777216))")
            except sqlite3.OperationalError as exc:
                require(exc.sqlite_errorcode==sqlite3.SQLITE_FULL)
                conn.rollback()
                require(not conn.execute("SELECT 1 FROM desk_policy WHERE key='qualification-disk'").fetchone())
                return "SQLITE_FULL_ROLLED_BACK"
            finally:
                conn.rollback()
    elif kind=="lease":
        held = event_store.claim("DESKTOP")
        require(held and event_store.valid("DESKTOP",held["token"]))
        sim.now+=event_store.LEASE_MS+1
        for _ in range(4):
            retry = event_store.claim("DESKTOP")
            require(retry and retry["token"]!=held["token"])
            require(event_store.valid("DESKTOP",retry["token"]))
            require(event_store.complete("DESKTOP",retry["token"],True)["state"]=="DELIVERED")
            sim.now+=event_store.RATE_MS
            if retry["id"]==held["id"]:
                require(retry["attempts"]==2)
                break
        else:
            raise ValueError("Missing original notification retry")
        require(not event_store.valid("DESKTOP",held["token"]))
        try:
            event_store.complete("DESKTOP",held["token"],True)
        except HTTPException as error:
            require(error.status_code==409)
        else:
            raise ValueError("Expired acknowledgement accepted")
        for stream in sim.books:
            renewed = stream_store.claim(stream,"1"*32)
            sim.books[stream] = (renewed["generation"],renewed["cursor"])
            sim.owners[stream] = ("1"*32,renewed["generation"])
        return "ACK_LOSS_FENCED"
    raise ValueError("Fault not observed")


def run():
    root = _check_profile()
    sys.modules.update(MetaTrader5=None,yfinance=None)
    from research_backend.app import db,paper_desk as desk,paper_runtime as runtime,paper_charts,event_store
    from research_backend.app.markets import providers,stream_store
    from scripts.paper_example import Example
    require(Path(db.DATABASE).resolve()==root/"research"/"tradeforge.sqlite3")
    providers.client = providers.read = providers.env = _offline
    event_store._binding = lambda:None
    db.initialize()
    sim = Example(SYMBOLS)
    providers.now = lambda:sim.now
    saved = root/"controlled.json"
    warm = None
    if saved.exists():
        for key,value in json.loads(saved.read_text()).items():
            setattr(sim,key,value)
        sim.owners = {k:tuple(v) for k,v in sim.owners.items()}
    else:
        sim.setup()
        sim.warm()
        warm = perf_counter_ns()
        sim.owners = {k:("1"*32,g) for k,(g,_) in sim.books.items()}
        event_store.save_preferences(event_store.Preferences(revision=0,desktop=True,stages=["PAPER_CLOSED","TEST_PULSE"]))
        runtime.change(desk.Change(action="ENABLE",revision="0"*64,consent=True,
            policy=desk.Limits(**POLICY),plan=sim.config.revision,registry_id=sim.config.registry_id,
            identities=list(sim.ids.values())))
    print(json.dumps(dict(ready=True,now=sim.now)),flush=True)
    for line in sys.stdin:
        command = json.loads(line)
        op = command["op"]
        result = {}
        if op=="quit":
            return
        if op=="chart":
            result = paper_charts.charts(after=command.get("cursor"))
        elif op=="verify":
            for group in sim.groups:
                stream_store.audit(group["stream_id"])
            first = command.get("after",0)
            events = event_store.page(after=first,limit=500)
            while events["items"] and events["items"][-1]["seq"]<events["latest"]:
                events = event_store.page(after=events["items"][-1]["seq"],limit=500)
            result = dict(books=_books(),seq=events["latest"],now=sim.now)
        elif op=="notify":
            from research_backend.app.markets.contracts import digest
            with db.transaction() as conn:
                conn.execute("BEGIN IMMEDIATE")
                key = digest(["pulse",sim.now])
                event_store.emit(conn,key=key,mode="SYSTEM",stage="TEST_PULSE",severity="INFO",at_ms=sim.now)
            job = event_store.claim("DESKTOP")
            require(job and job["event"]["key"]==key and event_store.valid("DESKTOP",job["token"]))
            require(event_store.complete("DESKTOP",job["token"],True)["state"]=="DELIVERED")
            result = dict(simulated=True)
        elif op=="fault":
            before = _books()
            result = dict(result=_fault(sim,command["kind"]))
            require(before==_books())
        elif op=="tick":
            phase = command["phase"]
            start = perf_counter_ns()
            if phase=="open":
                sim.tick()
            elif phase=="close":
                sim.prices = dict(EURUSD=110500,GBPUSD=110500,NSE=10600,BSE=10600)
                sim.tick()
            elif phase=="steady":
                for name in SYMBOLS:
                    base = 110500 if name.endswith("USD") else 10600
                    sim.prices[name] = base+5 if sim.prices[name]==base else base
                sim.tick()
            elif phase=="offline":
                pass
            else:
                require(phase=="reserve")
            committed = perf_counter_ns()
            state = runtime.tick({} if phase=="offline" else sim.owners)
            decided = perf_counter_ns()
            require(state=="MONITORING")
            result = dict(now=sim.now,commit_ns=warm if phase=="reserve" else committed,decision_ns=decided,
                          capture_ns=committed-start,phase=phase)
        elif op=="research":
            work = _research()
            start = perf_counter_ns()
            count,waiting,queued = _shadow_batch(sim) if command.get("shadow") else (0,0,0)
            result = dict(steps=work,shadow=count,waiting=waiting,queued=queued,elapsed_ns=perf_counter_ns()-start)
        elif op=="resources":
            from .benchmark_agent_explanations import memory,video
            result = dict(ram_mib=memory(),vram_mib=video(),worker_kib=resident_kib(),
                          profile_kib=sum(p.stat().st_size for p in root.rglob("*") if p.is_file())//1024)
        else:
            raise ValueError("Unsupported workload action")
        if op in ("tick","fault"):
            temporary = saved.with_suffix(".partial")
            temporary.write_text(json.dumps(_snapshot(sim)))
            temporary.replace(saved)
        print(json.dumps(result,separators=(",",":"),allow_nan=False),flush=True)


if __name__=="__main__":
    run()
