"""Exercise the migrated database on an isolated restore. Never submit orders."""
import argparse
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from unittest.mock import patch
from uuid import uuid4

import psycopg

from tradeforge import postgres
from tradeforge.pg_research import Research
from sqlalchemy.pool import NullPool


def must_fail(error, func):
    try:
        func()
    except error:
        return
    raise AssertionError("Expected operation to be rejected")


def check(database):
    if not re.fullmatch("restore_[0-9a-f]{12}", database):
        raise ValueError("Tests require a separate restore database")
    def app():
        return postgres.open_pg("research",database=database)
    with app() as pg:
        if pg.execute("SELECT current_database(),current_user").fetchone() != (database,"tf_app"):
            raise RuntimeError("Wrong verification target")
        must_fail(psycopg.errors.InsufficientPrivilege,lambda:pg.execute("CREATE TABLE research.not_allowed(id int)"))
        must_fail(psycopg.errors.InsufficientPrivilege,lambda:pg.execute("DELETE FROM control.identity"))
        must_fail(psycopg.errors.InsufficientPrivilege,lambda:pg.execute("SELECT 1 FROM legacy.files"))
    with postgres.open_pg("research","reader",database=database) as pg:
        must_fail(psycopg.errors.ReadOnlySqlTransaction,lambda:pg.execute("DELETE FROM trades WHERE false"))
    key = uuid4().hex
    with patch("tradeforge.pg_research.POOL",NullPool(app)), closing(Research(Path("."))) as db:
        db.execute("BEGIN IMMEDIATE")
        with closing(Research(Path("."))) as rival:
            rival.execute("PRAGMA busy_timeout=150")
            must_fail(sqlite3.OperationalError,lambda:rival.execute("BEGIN IMMEDIATE"))
            rival.rollback()
        db.execute("INSERT INTO paper_sessions VALUES(?,?,?,?,?,?,?)",(key,key,"now","{}","{}","{}",key))
        db.execute("INSERT INTO paper_commands VALUES(?,?,?,?,?,?)",(key,1,key,"{}",key,key))
        db.execute("INSERT INTO paper_events VALUES(?,?,?,?,?,NULL)",(key,1,1,"HALT",'{"symbol":"GBPUSD","reason":"STOP"}'))
        row = db.execute("SELECT message FROM lab_notices WHERE reference=?",(key,)).fetchone()
        assert row[0] == "HALT · GBPUSD · STOP · #1"
        db.execute("SAVEPOINT trial")
        must_fail(sqlite3.IntegrityError,lambda:db.execute("DELETE FROM paper_events WHERE session=?",(key,)))
        db.execute("ROLLBACK TO trial")
        must_fail(sqlite3.IntegrityError,lambda:db.execute("INSERT INTO paper_blocks VALUES(?,?,?)",(key+"?",1,b"x")))
        db.execute("ROLLBACK TO trial")
        db.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(key,"old"))
        db.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(key,"new"))
        assert db.execute("SELECT payload FROM desk_policy WHERE key=?",(key,)).fetchone()[0]=="new"
        for venue in ("NSE","BSE"):
            args = (key+venue,venue,"RELIANCE","2026-12-17","TEST","TRADE",1,0,"{}","test")
            sql = "INSERT OR IGNORE INTO market_hours VALUES(?,?,?,?,?,?,?,?,?,?)"
            assert db.execute(sql,args).rowcount==1
            assert db.execute(sql,args).rowcount==0
            db.execute("SAVEPOINT immutable")
            must_fail(sqlite3.IntegrityError,lambda:db.execute("UPDATE market_hours SET count=2 WHERE id=?",(key+venue,)))
            db.execute("ROLLBACK TO immutable")
        db.rollback()
        assert not db.execute("SELECT 1 FROM paper_sessions WHERE id=?",(key,)).fetchone()
        assert not db.execute("SELECT 1 FROM lab_notices WHERE reference=?",(key,)).fetchone()
    print("Role isolation, writer exclusion, HALT notice, immutable records, foreign keys, duplicate handling and rollback passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database")
    check(parser.parse_args().database)
