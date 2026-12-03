"""Re-run the unaltered recorded lifecycle assertions with primary response selection."""
import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[2]
front=root/"frontend"
out=Path(__file__).resolve().parent
spec=Path("recorded-e2e/recorded-workspace.spec.ts")
original=(front/spec).read_text()
old="const restored=page.waitForResponse(r=>r.url().includes('/market/candles?')&&r.url().includes(source));"
new="""const restored=page.waitForResponse(r=>{
    const url=new URL(r.url());
    return url.pathname.endsWith('/market/candles') && url.searchParams.get('source')===source
      && url.searchParams.get('symbol')==='EURUSD' && url.searchParams.get('timeframe')==='M5';
  });"""
assert original.count(old)==1
patched=original.replace(old,new)
variant="recorded-retest"
if "--unpaired" in sys.argv:
    variant="recorded-retest-unpaired"
    anchor="  await click('Bar replay');"
    assert patched.count(anchor)==1
    patched=patched.replace(anchor,"  await page.getByLabel('SMT comparison',{exact:true}).selectOption('none');\n"+anchor)
for rel,target in [("../storage/t06-input",root/"storage/t06-input"),("../.venv/Scripts/python.exe",Path(sys.executable))]:
    patched=patched.replace(f"resolve('{rel}')",json.dumps(target.as_posix()))
(out/(variant+".patch")).write_text("".join(difflib.unified_diff(original.splitlines(True),patched.splitlines(True),fromfile=str(spec),tofile="temporary copy")))
with tempfile.TemporaryDirectory(prefix="tradeforge-recorded-retest-",ignore_cleanup_errors=True) as tmp:
    copy=Path(tmp)/"frontend"
    shutil.copytree(front,copy,ignore=shutil.ignore_patterns("node_modules","dist","*test-results","*.log"))
    link=copy/"node_modules"
    subprocess.run(["powershell","-NoProfile","-Command",f"New-Item -ItemType Junction -Path '{link}' -Target '{front/'node_modules'}' | Out-Null"],check=True)
    try:
        (copy/spec).write_text(patched,encoding="utf8")
        env=dict(os.environ,PYTHONPATH=str(root),TRADEFORGE_E2E_PYTHON=sys.executable,TRADEFORGE_E2E_API_PORT="8395",TRADEFORGE_E2E_UI_PORT="4395")
        subprocess.run([shutil.which("npm.cmd"),"run","e2e","--","--config","playwright.recorded.config.ts",spec.as_posix(),
                        "--output",str(Path(tmp)/"results"),"--reporter=list"],cwd=copy,env=env,check=True)
    finally:
        os.rmdir(link)
