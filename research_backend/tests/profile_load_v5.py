"""Run as a foreground test from the repository root. Synthetic load is never trading evidence."""

import hashlib
import json
from dataclasses import asdict, replace
from multiprocessing import get_context
from time import perf_counter_ns

from test_v5_india_intraday import MINUTE, START, STOCK, Observation, compare, example, tape

from research_backend.app import forex_workspace, parity_crt_cases
from research_backend.app.markets.contracts import digest


def india(count):
    original = tape()
    result = []
    for i in range(count):
        key = f"fixture{i}"
        listing = replace(STOCK, key=key, issuer=key, isin=key)
        snapshot = original.snapshot.model_copy(
            update={"scope": original.snapshot.scope.model_copy(update={"subject": key})}
        )
        quotes = tuple(
            Observation(quote=example(ms, ask=price, listing=listing), checked_ms=ms + 3, committed=50)
            for ms, price in [
                (START + 20 * MINUTE + 100, 1013),
                (START + 35 * MINUTE + 100, 1020),
                (START + 50 * MINUTE + 20, 1040),
            ]
        )
        result.append(original.model_copy(update={"snapshot": snapshot, "listing": listing, "observations": quotes}))
    return tuple(result)


def fx():
    ref = "crt/phase3"
    feed = forex_workspace.Feed(profile="fx", source="DUKASCOPY_SAVED", feed_id="archive", symbol="EURUSD", digits=5)
    peer = feed.model_copy(update={"symbol": "GBPUSD"})
    window = parity_crt_cases.parent()
    pin = digest([ref, feed.model_dump(), peer.model_dump(), asdict(window)])
    return lambda: tuple(forex_workspace.replay("fx", feed, peer, window, ref, pin=pin)["history"] for _ in range(20))


def measure(fn):
    start = perf_counter_ns()
    rows = fn()
    elapsed = perf_counter_ns() - start
    encoded = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    start = perf_counter_ns()
    decoded = json.loads(encoded)
    if len(decoded) != len(rows):
        raise ValueError("Decoded row loss")
    cached = perf_counter_ns() - start
    return dict(scan_ms=elapsed / 1e6, decode_ms=cached / 1e6, receipt=hashlib.sha256(encoded).hexdigest())


def _profile(size, connection):
    try:
        if size:
            universe = india(size)

            def run():
                return [[row.model_dump(mode="json") for row in compare(item)] for item in universe]
        else:
            run = fx()
        measure(run)
        connection.send("ready")
        while connection.recv():
            connection.send(measure(run))
    finally:
        connection.close()


def benchmark():
    ctx = get_context("spawn")
    reports = []
    for size in (10, 200, 500):
        workers = []

        def receive(pipe):
            if not pipe.poll(45):
                raise TimeoutError("Load worker deadline")
            return pipe.recv()

        try:
            for scope in (size, 0):
                host, guest = ctx.Pipe()
                worker = ctx.Process(target=_profile, args=(scope, guest))
                worker.start()
                guest.close()
                workers.append((worker, host))
            pipes = [p for _, p in workers]
            for pipe in pipes:
                if receive(pipe) != "ready":
                    raise ValueError("Missing readiness")
            for i in range(3):
                samples = {}
                for paired in [True, False] if i % 2 else [False, True]:
                    results = []
                    for pipe in pipes:
                        pipe.send(True)
                        if not paired:
                            results.append(receive(pipe))
                    samples[paired] = [receive(p) for p in pipes] if paired else results
                alone, together = samples[False], samples[True]
                if any(x["receipt"] != y["receipt"] for x, y in zip(alone, together, strict=True)):
                    raise ValueError("Single and concurrent outputs diverged")
                if any(x["scan_ms"] >= 15000 or x["decode_ms"] >= 1000 for x in alone + together):
                    raise TimeoutError("Scenario budget exceeded")
                reports.append(dict(issuers=size, trial=i + 1, single=alone, paired=together))
        finally:
            for worker, pipe in workers:
                try:
                    pipe.send(False)
                except (BrokenPipeError, EOFError, OSError):
                    pass
                pipe.close()
                worker.join(10)
                if worker.is_alive():
                    worker.terminate()
                    worker.join()
    return reports


if __name__ == "__main__":
    print(json.dumps(benchmark()))
