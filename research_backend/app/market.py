"""Compatibility shim for research_backend.app.demo_market (renamed in W4-A)."""
import sys

from . import demo_market as _demo_market

sys.modules[__name__] = _demo_market

