"""Repeat the original four journeys, requiring the asynchronously loaded snapshot picker."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
old = here.parent/"mt5-cutoff-review/independent"
with tempfile.TemporaryDirectory() as run:
    run = Path(run)
    shutil.copyfile(old/"probe.py", run/"probe.py")
    js = (old/"browser.cjs").read_text(encoding="utf8")
    # On the corrected implementation the picker must load. The old probe also ran on
    # revisions where it did not exist and its immediate count could race the response.
    clause = "if(await picker.count()){"
    assert js.count(clause) == 1
    (run/"browser.cjs").write_text(js.replace(clause,"await expect(picker).toBeVisible(); {"),encoding="utf8")
    revision = subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    subprocess.run([sys.executable,str(run/"probe.py"),"--rev",revision,"--browser",
                    "--out",str(here/"prior-controls.json")],check=True)
subprocess.run([sys.executable,str(here/"verify_controls.py")],check=True)
