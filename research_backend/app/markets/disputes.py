"""Compare like cash M1 revisions under the same SQLite writer lock as publication."""
import json

from .contracts import canonical, check, digest


def group(day):
    return digest([day[k] for k in ("venue","symbol","day","basis","scale","currency")])


def index(conn, key, day):
    if day["venue"]=="FX" or day["basis"]!="TRADE":
        return
    scope=group(day)
    # A new partial page cannot bypass an existing scope lock or a reviewer pin.
    locked=conn.execute("SELECT 1 FROM cash_conflict WHERE scope=? LIMIT 1",(scope,)).fetchone()
    if not conn.execute("INSERT OR IGNORE INTO cash_revision VALUES(?,?,?)",(key,scope,int(bool(locked)))).rowcount:
        return
    bars={b[0]:b[1:] for b in day["bars"]}
    disputed=False
    for row in conn.execute("""SELECT h.id,h.payload FROM cash_revision r JOIN market_hours h ON h.id=r.id
                              WHERE r.scope=? AND r.id<>?""",(scope,key)):
        old=json.loads(row["payload"])
        check(digest(old)==row["id"],"Corrupt original revision",409)
        a,b=old["source"],day["source"]
        identity_changed=(old["provider"]==day["provider"]=="UPSTOX" and a!=b)
        mismatch=next((bar[0] for bar in old["bars"] if bar[0] in bars and bars[bar[0]]!=bar[1:]),None)
        if identity_changed or mismatch is not None:
            disputed=True
            conn.execute("INSERT INTO cash_conflict VALUES(?,?,?,?)",
                         (scope,row["id"],key,"IDENTITY" if identity_changed else str(mismatch)))
    if disputed:
        conn.execute("UPDATE cash_revision SET blocked=1 WHERE scope=?",(scope,))


def migrate(conn):
    for row in conn.execute("""SELECT h.id,h.payload FROM market_hours h
        WHERE h.basis='TRADE' AND h.venue IN ('NSE','BSE')
        AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=h.id) ORDER BY h.rowid"""):
        day=json.loads(row["payload"])
        check(digest(day)==row["id"],"Invalid session during upgrade",409)
        index(conn,row["id"],day)
    # Repair earlier non-overlap escapes without undoing any reopened dispute.
    conn.execute("""UPDATE cash_revision AS r SET blocked=1
       WHERE blocked=0 AND EXISTS (SELECT 1 FROM cash_conflict c WHERE c.scope=r.scope)
       AND r.id IS NOT (SELECT x.selected FROM cash_resolution x WHERE x.scope=r.scope
                        ORDER BY x.rowid DESC LIMIT 1)""")


def select(conn, key, reviewer, rationale, at, registry_id=None):
    row=conn.execute("SELECT scope FROM cash_revision WHERE id=? AND blocked=1",(key,)).fetchone()
    check(row,"No quarantined revision",409)
    scope=row[0]
    evidence=[dict(x) for x in conn.execute("""SELECT h.id,h.provider,h.day,h.symbol,h.venue
        FROM market_hours h JOIN cash_revision r ON h.id=r.id WHERE scope=? ORDER BY h.id""",(scope,))]
    if conn.execute("SELECT 1 FROM cash_conflict WHERE scope=? AND reason='IDENTITY'",(scope,)).fetchone():
        from . import acquisition,history
        check(registry_id,"A dated listing register is required for an identity dispute",409)
        day=history.read(key,inspection=True)
        rows=acquisition.active(registry_id,day["venue"],day["day"],day["day"])
        mapping=rows.get(day["symbol"])
        check(mapping and day["provider"]=="UPSTOX" and day["source"]==day["venue"]+"_EQ|"+mapping["isin"],
              "Selected revision lacks matching venue and ISIN evidence",409)
        for original in evidence:
            if original["id"]==key:
                original.update(registry_id=registry_id,mapping=mapping)
    conn.execute("INSERT INTO cash_resolution VALUES(?,?,?,?,?,?)",
                 (scope,key,reviewer,rationale,at,canonical(evidence)))
    conn.execute("UPDATE cash_revision SET blocked=(id<>?) WHERE scope=?",(key,scope))
    return dict(selected=key,evidence=evidence)
