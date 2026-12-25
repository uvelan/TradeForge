"""Preserve inactive test fixtures and legacy backups separately from active trading records."""
from hashlib import sha256
import json
import os
from pathlib import Path
import zlib

from tradeforge.postgres import open_pg


def inventory():
    root = Path("storage").resolve()
    index = root/"runtime/pg-inventory.json"
    if not index.exists():
        files = {str(p):p.stat().st_size for p in root.rglob("*")
                 if p.is_file() and p.suffix in (".sqlite3",".sqlite",".db",".db3")}
        with index.open("x",encoding="utf8") as handle:
            json.dump(files,handle)
    paths = json.loads(index.read_bytes())
    for key in paths:
        path = Path(key).resolve()
        if path in (root/"database/trading.sqlite3", root/"research/tradeforge.sqlite3"):
            continue
        if not path.is_relative_to(root) or path.suffix not in (".sqlite3",".sqlite",".db",".db3"):
            raise ValueError("Invalid archive path")
        for suffix in ("","-wal","-journal"):
            file = Path(str(path)+suffix)
            if suffix and not file.exists():
                continue
            if file.is_symlink() or not file.is_file():
                raise ValueError("Missing or linked archive")
            yield file.relative_to(root).as_posix(),file


    appdata = Path(os.environ["LOCALAPPDATA"])/"TradeForge"
    for folder in ("practice","Backups","reviews"):
        for file in sorted((appdata/folder).rglob("*")):
            if not file.name.endswith((".sqlite3",".sqlite3-wal",".sqlite3-journal",".sqlite",".db",".db3")):
                continue
            if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(appdata.resolve()):
                raise ValueError("Linked or missing legacy store")
            yield "windows/"+file.relative_to(appdata).as_posix(),file


def store():
    with open_pg("control","migration") as pg,pg.transaction():
        pg.execute("CREATE SCHEMA IF NOT EXISTS legacy")
        pg.execute("CREATE TABLE IF NOT EXISTS legacy.contents(digest text primary key, data bytea not null)")
        pg.execute("CREATE TABLE IF NOT EXISTS legacy.files(path text primary key,digest text references legacy.contents(digest),size bigint)")
        seen = {r[0] for r in pg.execute("SELECT digest FROM legacy.contents")}
        for key,path in inventory():
            raw = path.read_bytes()
            digest = sha256(raw).hexdigest()
            if digest not in seen:
                pg.execute("INSERT INTO legacy.contents VALUES (%s,%s)", (digest,zlib.compress(raw,1)))
                seen.add(digest)
            pg.execute("INSERT INTO legacy.files VALUES (%s,%s,%s) ON CONFLICT(path) DO NOTHING", (key,digest,len(raw)))
        check(pg)


def check(pg):
    for digest, data in pg.execute("SELECT digest,data FROM legacy.contents"):
        if sha256(zlib.decompress(data)).hexdigest() != digest:
            raise ValueError("Invalid archive checksum")
    saved = dict(pg.execute("SELECT path,digest FROM legacy.files").fetchall())
    for key,path in inventory():
        if saved.pop(key) != sha256(path.read_bytes()).hexdigest():
            raise ValueError("Inactive archive changed")
    if saved:
        raise ValueError("Missing archive")
    print(pg.execute("SELECT count(*),sum(size) FROM legacy.files").fetchone())


if __name__ == "__main__":
    store()
