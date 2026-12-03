"""Check relative Markdown targets and list the delivered artifacts by checksum."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote

root=Path(__file__).resolve().parents[2]
evidence=root/"tradeforge-audit-evidence"
bad=[]
checked=0
for file in [root/"TRADEFORGE_REPO_AUDIT.md",*sorted(evidence.rglob("*.md"))]:
    if not file.exists():
        bad.append([str(file),"missing report"])
        continue
    for target in re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)",file.read_text(encoding="utf-8-sig")):
        if "://" in target or target.startswith("#"):
            continue
        checked+=1
        path=file.parent/unquote(target.strip("<>").split("#",1)[0])
        if not path.exists():
            bad.append([file.relative_to(root).as_posix(),target])
print(json.dumps(dict(relative_links_checked=checked,broken=bad),indent=2))
assert not bad
manifest=evidence/"coordinator/files.sha256"
with manifest.open("w",encoding="utf8") as stream:
    for path in sorted(evidence.rglob("*")):
        if path.is_file() and path!=manifest and "__pycache__" not in path.parts and path.name!="delivery-check.log":
            with path.open("rb") as item:
                digest=hashlib.file_digest(item,"sha256").hexdigest()
            stream.write(f"{digest}  {path.relative_to(root).as_posix()}\n")
