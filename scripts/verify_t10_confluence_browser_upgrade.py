"""Compatibility shim for scripts.verify.verify_t10_confluence_browser_upgrade (grouped in W4-B)."""
import importlib
import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    _root = str(Path(__file__).resolve().parents[1])
    if _root not in sys.path:
        sys.path.insert(0, _root)
    runpy.run_module("scripts.verify.verify_t10_confluence_browser_upgrade", run_name="__main__")
else:
    sys.modules[__name__] = importlib.import_module("scripts.verify.verify_t10_confluence_browser_upgrade")
