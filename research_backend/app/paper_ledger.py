"""Compatibility shim for research_backend.app.paper_pool_ledger (renamed in W4-A)."""
import sys

from . import paper_pool_ledger as _paper_pool_ledger

sys.modules[__name__] = _paper_pool_ledger

