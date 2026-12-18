"""Seal external research evidence separately from the portable catalog export."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from scripts.t04_cutover_rehearsal import digest

# These are data-only roots. Never follow paths from a provider manifest.
ROOTS = (
    "research/crt-ny-forward", "midnight-history", "midnight-weekly",
    "midnight-calendar-v2", "midnight-fvg-quotes-v1", "crt-peers", "crt-extra-history",
    "crt-five-year/mt-extra", "crt-five-year/ex-extra",
    "runtime/midnight-monitor-reviewed-20261217", "runtime/midnight-monitor-20261217",
    "runtime/midnight-forward-20261217", "runtime/midnight-continuation-20261217",
    "runtime/midnight-regime-20261217",
)
SUFFIXES = {".json", ".jsonl", ".parquet", ".csv", ".ics", ".xml", ".npz", ".npy", ".gz"}
FORMAT = "tradeforge-external-evidence-v1"


def _plain(path):
    if path.is_symlink() or path.is_junction() or path.resolve() != path:
        raise ValueError("Linked evidence path")
    return path


def _files(path, *, source):
    for item in sorted(path.iterdir()):
        _plain(item)
        if item.is_dir():
            yield from _files(item, source=source)
        elif not item.is_file():
            raise ValueError("Unsupported entry")
        elif not source or item.suffix.lower() in SUFFIXES:
            yield item


def _inventory(root, *, source):
    if source:
        paths = []
        for name in ROOTS:
            path = _plain(root / name)
            if path.exists():
                paths.extend(_files(path, source=True))
    else:
        paths = _files(_plain(root), source=False)
    files = {}
    for path in paths:
        files[path.relative_to(root).as_posix()] = [path.stat().st_size, digest(path)]
    if not files:
        raise ValueError("No supplemental evidence")
    return files


def _summary(files):
    return {
        "files": len(files),
        "bytes": sum(row[0] for row in files.values()),
        "sha256": sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
        "absent_or_empty": [name for name in ROOTS if not any(k.startswith(name + "/") for k in files)],
    }


def verify(archive):
    archive = _plain(archive.absolute())
    if {p.name for p in archive.iterdir()} != {"files", "receipt.json"}:
        raise ValueError("Expected only the sealed payload and receipt")
    receipt = json.loads(_plain(archive / "receipt.json").read_bytes())
    actual = _inventory(archive / "files", source=False)
    if receipt != {"format": FORMAT, "files": actual}:
        raise ValueError("Supplemental evidence mismatch")
    return _summary(actual)


def capture(source, target):
    source, target = _plain(source.absolute()), _plain(target.absolute())
    if (target.is_relative_to(source) or source.is_relative_to(target) or target.exists()
            or not source.is_dir()):
        raise ValueError("Use an unused destination outside storage")
    files = _inventory(source, source=True)
    summary = _summary(files)
    if shutil.disk_usage(target.parent).free < summary["bytes"] + 16 * 1024 * 1024:
        raise ValueError("Insufficient space for supplemental backup")
    with TemporaryDirectory(dir=target.parent) as scratch:
        stage = Path(scratch) / "sealed"
        for relative in files:
            dest = stage / "files" / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(_plain(source / relative), dest)
        receipt = {"format": FORMAT, "files": files}
        (stage / "receipt.json").write_text(json.dumps(receipt, sort_keys=True), encoding="utf-8")
        if verify(stage) != summary or _inventory(source, source=True) != files:
            raise ValueError("Source changed during capture")
        if os.path.lexists(target):
            raise FileExistsError("Destination changed")
        stage.rename(target)
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    cli.add_argument("--capture-from", type=Path)
    args = cli.parse_args()
    try:
        result = capture(args.capture_from, args.archive) if args.capture_from else verify(args.archive)
    except (OSError, ValueError, RuntimeError, shutil.Error):
        cli.exit(1, "Unable to seal or verify supplemental evidence. Check paths, space and concurrent writes.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
