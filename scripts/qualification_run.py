"""Controlled four-slot rehearsal. No operator profile, scheduled service, external delivery or provider access."""
import argparse
from collections import defaultdict
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import json
import math
from pathlib import Path
import platform
import shutil
from queue import Queue
import subprocess
import sys
import tempfile
from threading import Thread
import time

from .qualification_ledger import require
from .qualification_worker import POLICY,SYMBOLS
from .verify_changes import environment,allocate_ports

ROOT = Path(__file__).resolve().parents[1]
SOAK = 72*3600
DISK_FLOOR_MIB = 1024


def capacity(report,*locations):
    free = min(shutil.disk_usage(path).free for path in locations)//(1024**2)
    report["min_free_mib"] = min(report.get("min_free_mib",free),free)
    if free<DISK_FLOOR_MIB:
        report["failures"].append("LOW_DISK")
        raise RuntimeError("Qualification stopped at reserved disk floor")


def sample(report,values):
    for name,value in values.items():
        if value is not None:
            report["resources"][name] = max(report["resources"].get(name,0),value)
    if values.get("worker_kib") is None or not report["observations"]:
        return
    series = report["residency"]
    if not series or series[-1]["restart"]!=report["restores"]:
        series.append(dict(restart=report["restores"],warm_kib=values["worker_kib"],samples=0))
    current = series[-1]
    current["samples"]+=1
    current.update(last_kib=values["worker_kib"],change_kib=values["worker_kib"]-current["warm_kib"])


class Client:
    """Bounded, line-oriented protocol with only owned child processes."""
    def __init__(self,cmd,env):
        self.proc = subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                     text=True,encoding="utf-8")
        self.queue = Queue()
        def receive():
            try:
                for line in self.proc.stdout:
                    self.queue.put(json.loads(line))
            finally:
                self.queue.put(None)
        Thread(target=receive,daemon=True).start()
        try:
            require(self.get()["ready"])
        except BaseException:
            self.stop(True)
            raise

    def get(self):
        data = self.queue.get(timeout=90)
        if data is None:
            raise RuntimeError("Missing qualification response")
        return data

    def send(self,op,**params):
        self.proc.stdin.write(json.dumps(dict(op=op,**params),allow_nan=False)+"\n")
        self.proc.stdin.flush()

    def call(self,op,**params):
        self.send(op,**params)
        return self.get()

    def stop(self,force=False):
        if self.proc.poll() is not None:
            return
        try:
            if force:
                self.proc.kill()
            else:
                self.send("quit")
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()


def stats(values):
    ordered = sorted(values)
    return dict(n=len(values),**{"p"+str(p):ordered[math.ceil(p*len(values)/100)-1] for p in (50,95,99)})


def targets(latency):
    limits = {"reserve_decision":2000,"commit_to_shadow":2000,"visible_change":3000,"visible_quote":3000}
    return {key:("UNMEASURED" if key not in latency else
                 "PASS" if latency[key]["p95"]<limit else "FAIL") for key,limit in limits.items()}


def write(folder,data):
    temporary = folder/"latest.partial"
    temporary.write_text(json.dumps(data,sort_keys=True,allow_nan=False,indent=2),encoding="utf-8")
    temporary.replace(folder/"latest.json")


def _model(env,port,pin):
    stamp = time.monotonic()
    run = subprocess.run([sys.executable,"-B","-m","scripts.benchmark_agent_explanations",
                          "--port",str(port),"--digest",pin],cwd=ROOT,env=env,
                         capture_output=True,text=True,timeout=150,check=True)
    evidence = json.loads(run.stdout)
    require(evidence["digest"]==pin and evidence["input"]=="SYNTHETIC" and not evidence["enabled"])
    return dict(seconds=round(time.monotonic()-stamp,2),calls=evidence["count"],
                grounded=evidence["grounded"],p95_ms=evidence["p95_ms"],vram_mib=evidence["model_vram_mib"])


def controlled(folder,duration,model_digest=None,port=11434):
    from hashlib import sha256
    require(duration==SOAK or 0<=duration<=3600)
    require(not model_digest or 60<=duration<=3600)
    folder.mkdir(parents=True,exist_ok=False)
    def head():
        return subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    build = head()
    sources = [Path(__file__),ROOT/"scripts/paper_example.py",ROOT/"scripts/qualification_worker.py",ROOT/"scripts/qualification_ledger.py",
               ROOT/"frontend/src/PaperCharts.tsx",ROOT/"frontend/src/PaperPlot.tsx",
               ROOT/"frontend/scripts/qualification-board.mjs",ROOT/"frontend/scripts/qualification-board.tsx"]
    def engine():
        files = sorted((ROOT/"research_backend/app").rglob("*.py"))
        return sha256(json.dumps([(p.relative_to(ROOT).as_posix(),sha256(p.read_bytes()).hexdigest())
                                  for p in files]).encode()).hexdigest()
    def manifest():
        return {p.name:sha256(p.read_bytes()).hexdigest() for p in sources}
    implementation = engine()
    pins = manifest()
    def check_build():
        require(head()==build and engine()==implementation and manifest()==pins)
        if duration==SOAK:
            require(not subprocess.check_output(["git","status","--porcelain","--untracked-files=all"],cwd=ROOT))
    check_build()
    config = dict(symbols=SYMBOLS,policy=POLICY,clock_step_ms=500,transport="PLAYWRIGHT_ROUTE",
                  offline=True,delivery="SIMULATED",duration=duration,model_digest=model_digest)
    report = dict(build=build,engine_sha256=implementation,mode="SYNTHETIC",order_authority=False,config=config,
                  input_sha256=sha256(json.dumps(config,sort_keys=True).encode()).hexdigest(),
                  source_sha256=pins,source_to_receipt_ms=0,source_clock="FIXTURE_IDENTICAL_TIMESTAMPS",
                  os=platform.system(),python=platform.python_version(),
                  provider_sessions=0,real_feed="UNVERIFIED",started=datetime.now(timezone.utc).isoformat(),
                  elapsed_seconds=0,cycles=0,restores=0,client_reconnects=0,simulated_ack=0,
                  status="RUNNING",continuous_72h=False,failures=[],faults=[],research_steps=0,
                  model="CONCURRENT_BENCHMARK" if model_digest else "OFF",model_runs=[],
                  latency_ms={},resources={},residency=[],ticks=0,sequence=0,observations=0,overlap_waits=0)
    write(folder,report)
    timings = defaultdict(list)
    def measure(stage,nanos):
        timings[stage].append(math.ceil(nanos/1000000))
    def persist():
        report["latency_ms"] = {k:stats(v) for k,v in timings.items() if v}
        report["p95_targets"] = targets(report["latency_ms"])
        write(folder,report)
    try:
        with tempfile.TemporaryDirectory(prefix="tf-controlled-") as d,ExitStack() as stack:
            tmp = Path(d)
            capacity(report,tmp,folder)
            (tmp/"controlled-test").touch()
            env = environment(tmp,allocate_ports(1)[0])
            env["LOCALAPPDATA"] = d
            def worker():
                check_build()
                child = Client([sys.executable,"-B","-m","scripts.qualification_worker"],env)
                stack.callback(child.stop)
                return child
            node = Client(["node","frontend/scripts/qualification-board.mjs"],env)
            stack.callback(node.stop)
            child = worker()
            cursor = None
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            start = last = time.monotonic()
            model_job = pool.submit(_model,env,port,model_digest) if model_digest else None
            def verify():
                check = child.call("verify",after=report["sequence"])
                require(check["seq"]>=report["sequence"])
                report.update(sequence=check["seq"],books=check["books"])
                return check
            def restart():
                nonlocal child
                before = verify()
                child.stop(True)
                child = worker()
                require(verify()==before)
                report["restores"]+=1
            def tick(phase,*,reopen=False):
                nonlocal cursor
                reply = child.call("tick",phase=phase)
                report["ticks"]+=1
                decided = reply["decision_ns"]
                measure(phase+"_decision",decided-reply["commit_ns"])
                if phase=="steady":
                    work = child.call("research",shadow=True)
                    report["research_steps"]+=work["steps"]
                    report["observations"]+=work["shadow"]
                    report["overlap_waits"]+=work["waiting"]
                    require(0<=work["queued"]<=16 and (not work["shadow"] or work["queued"]>0))
                    report["resources"]["queue_peak"] = max(report["resources"].get("queue_peak",0),work["queued"])
                    if work["shadow"]:
                        measure("observation_batch",work["elapsed_ns"])
                        measure("commit_to_shadow",time.perf_counter_ns()-reply["commit_ns"])
                    require(work["shadow"]+work["waiting"]==4)
                if phase not in ("offline","reserve"):
                    measure("stream_append",reply["capture_ns"])
                frame = child.call("chart",cursor=None if reopen else cursor)
                if cursor and not reopen:
                    require(frame["view"]=="RESUME")
                cursor = frame["cursor"]
                require(len(frame["lanes"])==4 and frame["order_authority"] is False)
                measure("snapshot",time.perf_counter_ns()-decided)
                mark = dict(reserve="reserved",open="open",offline="unpriced",close="closed").get(phase)
                drawn = node.call("show",frame=frame,reopen=reopen,mark=mark)
                require(drawn["rendered"]==4 and drawn["requests"]>0)
                measure("visible_quote" if phase=="steady" else "visible_change",time.perf_counter_ns()-decided)
                if phase!="steady":
                    report["research_steps"]+=child.call("research")["steps"]
                return frame
            first = tick("reserve")
            require(sum(x["status"]=="RESERVED" for x in first["lanes"])==3)
            for fault in ("duplicate","clock","disk"):
                report["faults"].append(child.call("fault",kind=fault)["result"])
            opened = tick("open")
            require(sum(x["status"]=="OPEN" for x in opened["lanes"])==3)
            restart()
            stale = tick("offline")
            require(sum(x["status"]=="UNPRICED" for x in stale["lanes"])==3)
            report["faults"].append("DROPPED_OWNER_UNPRICED")
            node.call("detach")
            closed = tick("close",reopen=True)
            require(sum(x["status"]=="CLOSED" for x in closed["lanes"])==3)
            report["client_reconnects"]+=1
            report["faults"].append(child.call("fault",kind="lease")["result"])
            restart()
            books = verify()["books"]
            require([b["net_minor"] for b in books]==[890,377] and
                    all(b["open"]==b["pending"]==0 for b in books))
            report["end_of_episode"] = books
            report["cycles"] = 1
            next_restart,next_sample = 1800,0
            while True:
                now = time.monotonic()
                elapsed = now-start
                require(now-last<120)
                last = now
                report["elapsed_seconds"] = int(elapsed)
                if elapsed>=next_sample or elapsed>=duration:
                    capacity(report,tmp,folder)
                    sample(report,child.call("resources"))
                    next_sample = elapsed+60
                    persist()
                if elapsed>=duration:
                    break
                if model_job and model_job.done():
                    report["model_runs"].append(model_job.result())
                    model_job = pool.submit(_model,env,port,model_digest)
                if elapsed>=next_restart:
                    restart()
                    node.call("detach")
                    cursor = None
                    report["client_reconnects"]+=1
                    next_restart = elapsed+1800
                tick("steady")
                if report["ticks"]%2==1:
                    report["simulated_ack"]+=int(child.call("notify")["simulated"])
                if report["ticks"]%60==0:
                    verify()
                time.sleep(max(0,min(10-(time.monotonic()-now),duration-elapsed)))
            require(verify()["books"]==books)
            check_build()
            if model_job:
                report["model_runs"].append(model_job.result())
            if duration>=60:
                require(report["simulated_ack"]>0 and report["observations"]>0)
            require(report["elapsed_seconds"]>=duration)
            persist()
            if duration==SOAK:
                require(report["restores"]>=140 and report["client_reconnects"]>=140 and
                        any(item["samples"]>1 for item in report["residency"]) and
                        all(value=="PASS" for value in report["p95_targets"].values()))
            report.update(status="PASS",continuous_72h=duration==SOAK,
                          measured_hz=round(report["ticks"]/max(1,report["elapsed_seconds"]),5))
    except BaseException as exc:
        report["continuous_72h"]=False
        report["failures"].append(type(exc).__name__)
        report["status"]="FAILED"
        raise
    finally:
        persist()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence",type=Path,required=True,help="Fresh private output directory")
    parser.add_argument("--soak",action="store_true",help="Require 72 real elapsed hours")
    parser.add_argument("--model-digest",help="Run a separate synthetic model benchmark alongside a short rehearsal")
    parser.add_argument("--port",type=int,default=11434)
    parser.add_argument("--seconds",type=int,default=0,help="Short rehearsal only, up to 3600 seconds")
    args = parser.parse_args()
    if args.soak and args.seconds:
        parser.error("Select one duration")
    print(json.dumps(controlled(args.evidence,SOAK if args.soak else args.seconds,
                                args.model_digest,args.port),sort_keys=True))


if __name__=="__main__":
    main()
