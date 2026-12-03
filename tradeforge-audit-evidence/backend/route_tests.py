"""Instrument additional passing fixture tests without overwriting coordinator receipts."""
import importlib.util
import re
import sys
from pathlib import Path

import pytest


out = Path(__file__).resolve().parent
root = out.parents[1]
spec = importlib.util.spec_from_file_location("audit_route_recorder", out.parent / "coordinator/routes.py")
routes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(routes)
suite, expression = sys.argv[1:3]
routes.out = out / ("route-tests-" + suite)
routes.out.mkdir(exist_ok=True)
paths = [str(path.relative_to(root)) for folder in ("tests", "research_backend/tests")
         for path in sorted((root / folder).glob("test_*.py")) if re.fullmatch(expression, path.stem)]
assert paths
routes.TestClient.send = routes.capture
arguments = ["-q", "-ra", "-p", "no:cacheprovider", *paths]
print("pytest", *arguments, flush=True)
raise SystemExit(pytest.main(arguments, plugins=[routes.Recorder()]))

