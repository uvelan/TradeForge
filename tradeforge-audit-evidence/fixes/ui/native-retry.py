"""Repeat the genuine pointer case with isolated ports and a longer runner timeout."""
from pathlib import Path
import sys

original = Path(__file__).resolve().parents[2] / "coordinator/native.py"
source = original.read_text(encoding="utf8").replace('"8373"', '"8378"').replace('"4373"', '"4378"')
source = source.replace('"--reporter=list"', '"--reporter=list", "--timeout=90000", "--grep", "' + (sys.argv[1] if len(sys.argv)>1 else 'first pointer placement, selection') + '"')
exec(compile(source, str(original), "exec"), {"__file__": str(original)})