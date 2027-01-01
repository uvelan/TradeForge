"""Reproduce only N01/N02 on the original, offline source. No network or service."""

import hashlib
import json
from unittest.mock import patch

from scripts.verify_independence import REFERENCE, ROOT, isolated_cli


def _measure():
    manifest = json.loads((REFERENCE / "baseline.json").read_text(encoding="utf-8"))
    for name in (
        "scripts/public_catalog.py",
        "research_backend/app/markets/research_lab.py",
        "research_backend/app/markets/imports.py",
    ):
        content = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(content).hexdigest() != manifest["reference_sha256"][name]:
            raise ValueError("Reproduce on the original control sources only")

    from research_backend.app.markets import intelligence, research_lab
    from scripts.public_catalog import announcements

    item, = announcements(b"""<rss><channel><item><title>EXAMPLE announces results</title>
<link>https://nsearchives.nseindia.com/example.pdf</link>
<pubDate>Fri, 02 Jan 2026 10:00:00 +0530</pubDate></item></channel></rss>""")
    target = dict(symbol="EXAMPLE", kind="NEWS", known=1000, title=item[3],
                  published=item[4], source=item[5], id="original")
    records = [target]

    def read():
        return research_lab.desk("NSE", ["EXAMPLE"], 2000)

    # Reproduce the bounded legacy read without depending on a running database.
    with (
        patch.object(intelligence, "enrich", return_value=[{"symbol": "EXAMPLE", "sector": "Example"}]),
        patch.object(intelligence, "facts", side_effect=lambda *a, limit: records[:limit]),
    ):
        first = len(read()["companies"]["EXAMPLE"]["news"])
        records[:0] = [dict(target, symbol="OTHER", id=str(i), known=1500) for i in range(513)]
        after = len(read()["companies"]["EXAMPLE"]["news"])
        records[:] = [dict(target, symbol=item[1] or "*")]
        wildcard = read()

    company = len(wildcard["companies"]["EXAMPLE"]["news"])
    general = len(wildcard["macro"])
    return (
        f"NSE RSS parser returned empty symbol: {item[1]!r}\n"
        f"Eligible company headlines before unrelated facts: {first}\n"
        f"Eligible company headlines shown after 513 newer unrelated facts: {after}\n"
        f"Company and general counts for wildcard: {company} {general}\n"
    )


def main():
    with isolated_cli():
        return _measure()


if __name__ == "__main__":
    observed = main()
    if observed != (REFERENCE / "diagnostic.txt").read_text(encoding="utf-8"):
        raise SystemExit("Pinned diagnostic mismatch")
    print(observed, end="")
