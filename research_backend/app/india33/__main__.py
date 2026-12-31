"""Generate a local India v3.3 report on stdout, never a server."""

import argparse
import sys

from .workbench import build, render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("html", "json", "md", "csv"), default="html")
    parser.add_argument(
        "--development", action="store_true", help="read only the verified 30 December development panel on stdin"
    )
    args = parser.parse_args()
    data = None
    if args.development:
        data = sys.stdin.buffer.read(500001)
        if not data:
            parser.error("missing development panel")
    sys.stdout.buffer.write(render(build(data), args.format).encode("utf-8"))


if __name__ == "__main__":
    main()
