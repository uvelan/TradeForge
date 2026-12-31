"""Build exact Windows and Linux install profiles using only the standard library."""

import argparse
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = "requirements.lock"
VERIFICATION = "requirements-dev.lock"
PYTHON_LOCKS = (RUNTIME, VERIFICATION)
PIN = re.compile(r"([\w.-]+)==([\w.+!-]+)(?:\s*;\s*(.+))?")
DIGEST = re.compile(r"--hash=sha256:[0-9a-f]{64}")


def entries(text):
    """Treat a pin and all of its hashes as a single logical line."""
    partial = ""
    for line in text.splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        if line.endswith("\\"):
            partial += line[:-1].rstrip() + " "
            continue
        record = partial + line
        partial = ""
        spec, *hashes = re.split(r"\s+(?=--hash=)", record)
        pin = PIN.fullmatch(spec)
        if not pin or not hashes or not all(map(DIGEST.fullmatch, hashes)):
            raise ValueError(f"Expected a pinned package with SHA-256 hashes: {spec}")
        name = re.sub(r"[-_.]+", "-", pin[1]).lower()
        yield name, pin[2], pin[3], record
    if partial:
        raise ValueError("Unfinished lock entry")


def profile(root, *, verification, public):
    files = PYTHON_LOCKS if verification else (RUNTIME,)
    pins = {}
    for filename in files:
        rows = list(entries((root / filename).read_text(encoding="utf-8")))
        if not rows:
            raise ValueError(f"Empty lock: {filename}")
        for name, version, marker, record in rows:
            if name in pins:
                raise ValueError(f"Duplicate lock entry for {name}")
            pins[name] = (version, marker, record)
    if public or os.name != "nt":
        pins.pop("metatrader5", None)
    return pins


def render(root=ROOT, *, verification=False, public=False):
    pins = profile(root, verification=verification, public=public)
    return "".join(f"{record}\n" for _, _, record in pins.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", action="store_true", help="Exclude MT5 even on Windows")
    parser.add_argument("--verification", action="store_true", help="Include locked test and CI tools")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    content = render(verification=args.verification, public=args.public)
    with args.out.open("x", encoding="utf-8", newline="\n") as target:
        target.write(content)


if __name__ == "__main__":
    main()
