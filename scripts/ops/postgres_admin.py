"""Local WSL provisioning and encrypted recovery utilities, separate from the API."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import time
from uuid import uuid4

from tradeforge.postgres import PORT, protect, settings, vault


def linux(*args, data=None):
    return subprocess.run(["wsl.exe", "-d", "TradeForge", "-u", "postgres", "--exec", *args],
                          input=data, stdout=subprocess.PIPE, check=True).stdout


def admin(sql, database="postgres"):
    return linux("psql", "-XqAt", "-p", str(PORT), "-d", database, "-v", "ON_ERROR_STOP=1",
                 data=sql.encode())


def provision():
    folder = vault()
    folder.mkdir(parents=True, exist_ok=True)
    instance = uuid4().hex
    for role in ("migration", "reader", "app"):
        file = folder / (role + ".bin")
        if not file.exists():
            cfg = dict(instance=instance, password=secrets.token_hex(32), database="tradeforge")
            with file.open("xb") as f:
                f.write(protect(json.dumps(cfg).encode()))
        cfg = settings(role)
        instance = cfg["instance"]
        if not admin(f"SELECT 1 FROM pg_roles WHERE rolname='tf_{role}';").strip():
            assert len(bytes.fromhex(cfg["password"])) == 32
            admin(f"CREATE ROLE tf_{role} LOGIN PASSWORD '{cfg['password']}';")
    if not admin("SELECT 1 FROM pg_database WHERE datname='tradeforge'").strip():
        admin("CREATE DATABASE tradeforge OWNER tf_migration TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C';")
    admin("""REVOKE ALL ON DATABASE tradeforge FROM PUBLIC;
             GRANT CONNECT ON DATABASE tradeforge TO tf_app,tf_reader;
             REVOKE ALL ON SCHEMA public FROM PUBLIC;
             ALTER ROLE tf_reader SET default_transaction_read_only=on;""", "tradeforge")
    print("Local database and three restricted roles provisioned")


def seal(path, data):
    with path.open("xb") as out:
        out.write(protect(data))
    raw = protect(path.read_bytes(), True)
    if raw != data:
        raise ValueError("Backup encryption verification failed")
    print(path.name, len(data), hashlib.sha256(data).hexdigest())
    return raw


def drill(folder):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    start = time.monotonic()
    # These files are already DPAPI protected. Preserve the application binding
    # explicitly because Store Python can redirect LOCALAPPDATA.
    if (vault() / "active.json").exists():
        files = {name:(vault()/name).read_bytes().hex()
                 for name in ("active.json","app.bin","reader.bin","migration.bin")}
        seal(folder / f"profile-{stamp}.dpapi", json.dumps(files).encode())
    seal(folder / f"roles-{stamp}.dpapi", linux("pg_dumpall", "-p", str(PORT), "--roles-only"))
    raw = seal(folder / f"tradeforge-{stamp}.dump.dpapi",
               linux("pg_dump", "-p", str(PORT), "-Fc", "-d", "tradeforge"))
    target = "restore_" + uuid4().hex[:12]
    admin(f"CREATE DATABASE {target} OWNER tf_migration TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C';"
          f"REVOKE ALL ON DATABASE {target} FROM PUBLIC;")
    linux("pg_restore", "-p", str(PORT), "-d", target, "--exit-on-error", "--single-transaction", data=raw)
    print("Restored", target, "in", round(time.monotonic()-start, 2), "seconds")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("provision", "drill"))
    parser.add_argument("--folder", type=Path)
    args = parser.parse_args()
    if args.action == "provision":
        provision()
    else:
        drill(args.folder)
