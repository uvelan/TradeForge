"""Compare fresh serial, parallel and incremental research on identical archived inputs."""
import argparse
from datetime import date
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from research_backend.app.config import STORAGE_ROOT
from scripts.midnight_learning import canonical, require
from scripts.midnight_rejection_audit import audit
from scripts.midnight_research_cache import atomic_write


def benchmark(through, folder, workers, repeats):
    folder.mkdir(parents=True, exist_ok=True)
    samples = []
    expected = None
    with TemporaryDirectory(prefix="midnight-bench-", dir=folder) as temp:
        cache = Path(temp)
        for mode in ("serial", "parallel", "incremental"):
            for i in range(repeats):
                path = None if mode == "serial" else cache / str(i)
                stats = dict(mode=mode)
                start = perf_counter()
                result = audit(through, workers=workers if mode == "parallel" else 1,
                               cache_dir=path, stats=stats)
                seconds = perf_counter() - start
                fingerprint = sha256(canonical(result).encode()).hexdigest()
                if expected is None:
                    expected = fingerprint
                require(expected == fingerprint, "Research results differ between runs")
                require(mode != "incremental" or stats["misses"] == 0, "Unexpected cache miss")
                stats.update(seconds=round(seconds, 3), observations=result["observations"],
                             cache_bytes=sum(p.stat().st_size for p in path.glob("*")) if path else 0)
                samples.append(stats)
                print(stats, flush=True)
    return dict(through=str(through), sha256=expected, samples=samples,
                median_seconds={m: median(s["seconds"] for s in samples if s["mode"] == m)
                                for m in ("serial", "parallel", "incremental")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=(2, 3), default=3)
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args()
    result = benchmark(args.through, args.cache_dir, args.workers, args.repeats)
    atomic_write(STORAGE_ROOT / "runtime/midnight-rejection-audit/benchmark.json", result)
    print(result["sha256"], result["median_seconds"])
