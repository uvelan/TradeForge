"""Run only archive-dependent jobs. Keep detailed source receipts on this machine."""
import argparse
import os
from pathlib import Path

from scripts import verify_changes as runner


def main(out):
    out=out.resolve()
    if out.is_relative_to(runner.ROOT):
        raise ValueError("Evidence must be outside the checkout")
    available=[job for job,var in runner.SOURCES.items() if os.environ.get(var)]
    for job in available:
        source=Path(os.environ[runner.SOURCES[job]]).resolve()
        if source.is_relative_to(runner.ROOT) or out.is_relative_to(source) or source.is_relative_to(out):
            raise ValueError("Separate source, evidence and checkout")
    out.mkdir(parents=True,exist_ok=False)
    runner.dependencies(runner.FULL)
    report=dict(head=runner.clean_head(),results=[],mode="private-only")
    for job,ports in zip(runner.SOURCES,runner.allocate_ports(len(runner.SOURCES))):
        row=dict(job=job,status="BLOCKED")
        try:
            if job not in available:
                row["reason"]=runner.SOURCES[job]+" unset"
            else:
                before=runner.preflight([job],out)[job]
                row=runner.execute(job,out,ports,1,before,private_only=True)
                row["source_final"]=runner.inspect_source(job,before)
        except (ValueError,OSError) as exc:
            row.update(status="BLOCKED",reason=str(exc))
        report["results"].append(row)
        report["status"]=runner.verdict(report["results"])
        runner.checkpoint(out/"report.json",report)
        print(job,row["status"])
    return {"PASS":0,"FAIL":1,"BLOCKED":2}[report["status"]]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    raise SystemExit(main(parser.parse_args().out))
