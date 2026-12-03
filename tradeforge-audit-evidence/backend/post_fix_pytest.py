import re
import sys
from pathlib import Path

import pytest


class ExactCollectionShard:
    def __init__(self, start, end):
        self.start, self.end = start, end
        catalog = Path(__file__).parent / "post-fix-pytest-collected.txt"
        self.ids = [line for line in catalog.read_text(encoding="utf-8-sig").splitlines()
                    if re.match(r"^(tests|research_backend/tests)/.*::", line)]

    def pytest_collection_modifyitems(self, config, items):
        nodeids = [item.nodeid for item in items]
        if nodeids != self.ids:
            pytest.exit("Collection order or IDs differ from the interrupted run's snapshot", returncode=2)
        start, end = self.start, self.end
        if not 0 <= start < end <= len(items):
            pytest.exit("Invalid shard bounds", returncode=2)
        config.hook.pytest_deselected(items=items[:start] + items[end:])
        items[:] = items[start:end]
        print(f"Verified {len(nodeids)} identical IDs and ordering. Running offsets [{start}, {end}).")


if __name__ == "__main__":
    start, end = map(int, sys.argv[1:])
    arguments = ["-vv", "-ra", "-p", "no:cacheprovider", "tests", "research_backend/tests"]
    raise SystemExit(pytest.main(arguments, plugins=[ExactCollectionShard(start, end)]))


