"""Reconstruct a quality model using only resolved observations before the NY session."""
import json

from .midnight_market import stamp
from .midnight_quality import Quality


def model_before(conn, run, symbol, day, reference):
    model = Quality()
    args = run, symbol, day.isoformat(), reference, stamp(day)
    for r in conn.execute("""SELECT bucket,outcome,count(*) FROM midnight_quality_windows
                WHERE run_id=? AND symbol=? AND day<? AND day<>? AND decision+30<?
                GROUP BY bucket,outcome""", args):
        model.observe(*r)
    for r in conn.execute("""SELECT forecast,filled FROM midnight_quality_decisions
                WHERE run_id=? AND symbol=? AND day<? AND day<>? AND resolved<? AND filled IS NOT NULL
                ORDER BY decision""",args):
        model.attempts.append((json.loads(r[0])["coords"],r[1]))
    return model
