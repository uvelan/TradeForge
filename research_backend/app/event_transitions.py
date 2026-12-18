"""Project approved stage fields only. Never copy credentials, account names or raw messages."""
from . import event_store
from .markets.contracts import canonical, digest


def paper(conn, before, after, event, receipt):
    data, outcome = event["data"], event["outcome"]
    item = event["evidence"].get("item")
    if before and not item and "reservation" in data:
        key = data["reservation"]
        slot = before["positions"].get(key) or before["pending"].get(key)
        if slot:
            item = slot["item"]
    stage = outcome["status"]
    if stage == "OPEN" and data["reservation"] in after["pending"]:
        stage = "PARTIAL_ENTRY"
    if stage == "REJECTED" and data.get("action") == "EXIT":
        stage = "EXIT_REJECTED"
    severity = ("CRITICAL" if stage in ("UNPRICED","EXIT_REJECTED") else
                "WARNING" if stage in ("REJECTED","EXPIRED") else "INFO")
    scope = dict(venue=item["venue"],symbol=item["symbol"]) if item else {}
    event_store.emit(conn,key=receipt,stage=stage,mode="PAPER",at_ms=event["stamp"],
                     severity=severity,reason=outcome.get("reason"),lesson="paper.reservations.v1",**scope)
    if before and len(after["unsettled"]) > len(before["unsettled"]):
        event_store.emit(conn,key=digest([receipt,"UNSETTLED"]),stage="UNSETTLED",mode="PAPER",
                         at_ms=event["stamp"],severity="CRITICAL",lesson="paper.reservations.v1",**scope)


def company(conn, key, record, stamp):
    kind = record["kind"]
    if kind == "FILING":
        stage = "FILING_REVISED" if record["replaces"] else "FILING_AVAILABLE"
    elif kind == "ACTION":
        stage = "CORPORATE_ACTION"
    else:
        stage = kind + "_UPDATED"
    event_store.emit(conn,key=key,stage=stage,mode="RESEARCH",at_ms=stamp,venue=record.get("venue"),
                     symbol=record.get("symbol"),severity="INFO",lesson="invest.revisions.v1")


def plan(conn, saved):
    event_store.emit(conn,key=saved["revision"],stage="CAPTURE_ENABLED" if saved["enabled"] else "CAPTURE_STOPPED",
                     mode="OBSERVATION",at_ms=saved["changed_ms"],severity="INFO",lesson="capture.rotation.v1")


def observations(conn, members, state, batch, stamp, previous_segments):
    """Keep the raw stream separate. Create a notification only for a state transition."""
    import json
    key = "EVENT_V1/coverage/" + state["stream_id"]
    previous = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (key,)).fetchone()
    initial = json.loads(previous[0]) if previous else {}
    status = dict(initial)
    by_id = {item["identity"]:item for item in members}
    for index in range(max(previous_segments,1)+1,state["segments"]+1):
        event_store.emit(conn,key=digest([state["checkpoint"],"SEGMENT",index]),stage="SEGMENT_ROTATED",
                         mode="OBSERVATION",severity="INFO",at_ms=stamp,lesson="capture.rotation.v1")
    for row in batch:
        if "seq" not in row:
            continue
        item = by_id[row["identity"]]
        if row["kind"] == "REVISION" or row["late"] and row["kind"] == "QUOTE":
            stage, level = "HISTORY_REVISED", "INFO"
        else:
            code = row.get("reason","QUOTE")
            if status.get(row["identity"]) == code:
                continue
            status[row["identity"]] = code
            stage, level = ("FEED_GAP","WARNING") if row["kind"] == "GAP" else ("FEED_AVAILABLE","INFO")
        event_store.emit(conn,key=digest([state["checkpoint"],row["seq"]]),stage=stage,
                         severity=level,mode="OBSERVATION",at_ms=stamp,reason=row.get("reason"),
                         symbol=item["symbol"],venue=item["venue"],lesson="capture.rotation.v1")
    if initial != status:
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(key,canonical(status)))
