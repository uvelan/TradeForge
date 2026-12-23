"""Bounded synthetic capture faults. Only temporary SQLite stores and fake clocks."""

import errno
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from test_stream_store import BASE, OWNER, PEER, STREAM, clock, gap, publish, quote
from research_backend.app import db
from research_backend.app.markets import stream_store as streams
from scripts import qualification_run


def test_rotating_four_symbol_batches_equal_single_pass_after_resume(clock):
    flat = "e" * 64
    symbols = [str(i) * 64 for i in range(4)]
    tape = [quote(i, identity=symbols[i % 4]) for i in range(144)]
    tape[51] = gap(51, identity=symbols[3], reason="RECONNECT")
    streams.claim(flat, OWNER)
    streams.append(flat, OWNER, 1, expected_cursor=0, cursor=len(tape), rows=tape)
    streams.claim(STREAM, OWNER, max_rows=7)
    prefix = publish(tape[:53], 53)
    assert prefix["gaps"] == 1 and prefix["watermarks"][symbols[3]] < BASE + 53
    clock[0] = prefix["expires_ms"]
    takeover = streams.claim(STREAM, PEER)
    assert takeover["generation"] == 2 and takeover["cursor"] == 53
    with pytest.raises(HTTPException) as stale:
        publish(tape[53:56], 56, 53)
    assert stale.value.status_code == 409
    cursor = 53
    while cursor < len(tape):
        end = min(len(tape), cursor + 19)
        publish(tape[cursor - 2:end], end, cursor, PEER, 2)
        cursor = end
    recovered = streams.audit(STREAM)
    assert (recovered["seq"], recovered["cursor"], recovered["duplicates"]) == (144, 144, 10)
    assert recovered["gaps"] == 1 and recovered["segments"] > 20
    assert recovered["watermarks"] == {s: BASE + 140 + i for i, s in enumerate(symbols)}
    pages = [streams.replay(STREAM, offset, 11) for offset in range(0, 144, 11)]
    assert [r for page in pages for r in page] == streams.replay(flat)


def test_reserved_space_and_storage_failure_leave_the_prefix_replayable(clock, monkeypatch, tmp_path):
    streams.claim(STREAM, OWNER, max_rows=1)
    committed = publish([quote(1)], 1)
    report = {"failures": []}
    monkeypatch.setattr(qualification_run.shutil, "disk_usage",
                        lambda p: SimpleNamespace(free=(1024 if p == tmp_path else 1023) * 1024**2))
    with pytest.raises(RuntimeError, match="reserved disk floor"):
        qualification_run.capacity(report, tmp_path, tmp_path / "simulated-spool")
    assert report == {"failures": ["LOW_DISK"], "min_free_mib": 1023}

    def out_of_space(*args):
        # The append has written its provisional block, checkpoint and cache by this point.
        raise OSError(errno.ENOSPC, "synthetic shadow write")

    with pytest.raises(OSError) as exc:
        publish([quote(2)], 2, 1, transition=out_of_space)
    assert exc.value.errno == errno.ENOSPC and streams.audit(STREAM) == committed
    publish([quote(2)], 2, 1)
    assert [r["seq"] for r in streams.replay(STREAM)] == [1, 2]


def test_process_loss_between_block_and_commit_does_not_advance_cursor(clock, tmp_path):
    streams.claim(STREAM, OWNER, max_rows=1)
    committed = publish([quote(1)], 1)
    child = """
import os, sys, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from research_backend.app import db
from research_backend.app.markets import stream_store, providers
db.DATABASE = Path(sys.argv[2])
providers.now = lambda: int(sys.argv[3])
def terminate(conn, state, rows, *args):
    if state['seq'] == 2 and state['cursor'] == 2:
        os._exit(83)
stream_store.append(sys.argv[4], sys.argv[5], 1, expected_cursor=1, cursor=2,
                    rows=[json.loads(sys.argv[6])], transition=terminate)
"""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TRADEFORGE_")}
    env.update(TRADEFORGE_STORAGE=str(tmp_path), TRADEFORGE_DATA_DIR=str(tmp_path / "research"),
               LOCALAPPDATA=str(tmp_path))
    result = subprocess.run([sys.executable, "-I", "-c", child, str(Path(__file__).resolve().parents[2]),
                             str(db.DATABASE), str(clock[0]), STREAM, OWNER, json.dumps(quote(2))],
                            timeout=40, env=env, capture_output=True)
    assert result.returncode == 83, result.stderr[-500:]
    assert streams.audit(STREAM) == committed
    clock[0] = committed["expires_ms"]
    resumed = streams.claim(STREAM, PEER)
    assert resumed["cursor"] == 1
    publish([quote(1), quote(2)], 2, 1, PEER, resumed["generation"])
    after = streams.audit(STREAM)
    assert (after["seq"], after["duplicates"], after["segments"]) == (2, 1, 2)
