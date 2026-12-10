"""Run the original assertions against the new four-journey receipt without changing its predecessors."""
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
old = here.parent / "mt5-cutoff-review" / "independent"
fixture = Path("mt5-time-review/independent/tradeforge-independent-legacy-61.json")
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    probe = root / "mt5-cutoff-review/independent"
    shutil.copytree(old, probe)
    (root / fixture).parent.mkdir(parents=True)
    shutil.copyfile(here.parent / fixture, root / fixture)
    shutil.copyfile(here / "prior-controls.json", probe / "after.json")
    subprocess.run([sys.executable, str(probe/"verify.py")], check=True)
