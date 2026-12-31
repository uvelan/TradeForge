# Python installation profiles

Run from the repository root in a new external 64-bit CPython 3.13 virtual environment. Choose an unused output file under a disposable directory outside the checkout. The profile generator needs only the standard library and refuses to overwrite an existing file.

| Purpose | Profile options | Contents |
|---|---|---|
| Terminal | none | Runtime, including MT5 only on Windows |
| Preview or browser server | `--public` | Runtime without MT5 on either platform |
| Public verification and load tests | `--public --verification` | Public runtime plus test and CI tools |
| Authorized private verification | `--verification` | Runtime plus test and CI tools |

For example, in PowerShell use the public verification environment for pytest, the archive availability and selected review probes, the test collector, and the public verifier.

```powershell
$profileLock = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString("N") + ".lock")
python -m scripts.dependency_profiles --public --verification --out "$profileLock"
python -m pip install --require-hashes -r "$profileLock"
python -m pip check
python -m pytest -q tests/test_dependency_profiles.py tests/test_verify_changes.py
```

Stop on any command failure. Use a clean profile for each role. Installing fewer packages into a populated environment does not remove the old ones. The optional Python 3.12 Linux research lab retains its own independent lock. Private verification requires an explicitly selected reviewed branch and exact SHA. The PowerShell wrapper keeps the old branch default and also accepts `-Branch feat/TF-V31-...`. Never send its evidence to public CI.

## Regenerating the pair

`requirements.in` and `requirements-dev.in` contain direct inputs. `requirements.lock` contains the full runtime closure. `requirements-dev.lock` contains the additional tools and their dependencies, excluding anything already present at the same version in the runtime. Install both together when verifying. The Windows marker on MetaTrader5 must survive resolution.

For a hash refresh of the current pinned versions, use uv 0.14.0 on Linux with CPython 3.13. The commands below produce review copies outside the checkout.

```bash
set -euo pipefail
staging=$(mktemp -d)
for lock in requirements requirements-dev; do
  python - "$lock.lock" > "$staging/$lock.in" <<'PY'
import pathlib, sys
from scripts.dependency_profiles import entries
for _, _, _, record in entries(pathlib.Path(sys.argv[1]).read_text(encoding="utf8")):
    print(record.split(" --hash=", 1)[0])
PY
  uv pip compile --no-annotate --no-header --universal --no-deps --generate-hashes \
    --python-version 3.13 "$staging/$lock.in" -o "$staging/$lock.lock"
done
```

For dependency changes, first run `uv pip compile --universal --python-version 3.13` on the runtime input, then resolve both inputs together constrained to those runtime pins. Review both Windows and Linux dependency trees, preserving platform markers and exact pins. Separate the resolved requirements into the runtime and additional tool lists by normalized package name, rejecting any conflicting shared version. Use these full pin lists instead of extracting the old versions in the hash-refresh recipe. Never apply `--no-deps` directly to the short input files.

Review added, removed and changed distributions and hashes. Rebuild each supported role from a fresh environment, run pip check, the focused tests and applicable platform verification. Verify that missing or changed packages fail preflight. Update both locks, both inputs, consumers, tests and the version matrix together. Preserve known-good versions and rebuild from them for rollback.
