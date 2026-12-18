"""Offline synthetic parity verification. Rebuild only on explicit request."""
import argparse

from research_backend.app import strategy_parity as parity


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write",action="store_true",help="Replace the public synthetic receipts")
    options = parser.parse_args()
    rows = parity.build()
    encoded = parity.encode(rows)
    if options.write:
        parity.INDEX.write_text(encoded,encoding="utf-8",newline="\n")
    if encoded != parity.INDEX.read_text(encoding="utf-8"):
        parser.error("Packaged evidence differs from the current deterministic replay")
    checked = parity.load()
    print(len(rows),"synthetic comparisons across",len({r["ref"] for r in rows}),"versions",checked["root"])


if __name__=="__main__":
    main()
