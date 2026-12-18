"""One opt-in observation plan per profile. Physical segment rollover never changes it."""
from datetime import UTC, date, datetime
import json
from pathlib import Path
import platform
import sqlite3
from typing import Literal
from uuid import uuid4

from pydantic import model_validator

from .. import db
from . import instrument_registry as registry, providers
from .contracts import IST, Input, canonical, check, digest

KEY = "ROLLING_CAPTURE_V1"
EMPTY = dict(enabled=False, revision="0"*64, groups=[], registry_id=None, started_ms=None, follow_dates=False)


class Change(Input):
    revision: registry.Key
    action: Literal["START", "STOP"]
    registry_id: registry.Key | None = None
    consent: bool = False
    follow_dates: bool = False

    @model_validator(mode="after")
    def confirmed(self):
        if self.action == "START" and (not self.registry_id or not self.consent):
            raise ValueError("Confirm the selected registry before collecting data")
        if self.action == "STOP" and (self.registry_id or self.consent or self.follow_dates):
            raise ValueError("Stop requires the current revision only")
        return self


def _profile():
    return digest([str(Path(db.DATABASE).resolve()), str(Path.home()), platform.node()])


def read(conn):
    row = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (KEY,)).fetchone()
    order = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
    latest = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {order} DESC LIMIT 1",
                          (KEY,)).fetchone()
    if not row and not latest:
        return EMPTY
    error = "Rolling capture settings failed integrity checks"
    check(row and latest, error, 409)
    try:
        receipt = json.loads(latest[1])
        check(latest[0] == digest([KEY,receipt]), error, 409)
        saved = dict(receipt, revision=latest[0])
        check(canonical(saved) == row[0], error, 409)
        return saved
    except (TypeError, ValueError):
        check(False, error, 409)


def current():
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return read(conn)


def available(conn, provider, venue):
    """Called inside the original bounded recorder's serialized claim."""
    plan = read(conn)
    check(not plan["enabled"] or not any(g["venue"] == venue and g["provider"] == provider
                                         for g in plan["groups"]),
          "Stop rolling observation on this provider and venue first", 409)


def _day(venue, stamp):
    return datetime.fromtimestamp(stamp // 1000, UTC if venue == "FX" else IST).date().isoformat()


def _start(conn, req, now):
    saved = registry.read(conn, req.registry_id)
    check(saved["created_ms"] <= now and registry.current_id(conn, saved["day"]) == saved["id"],
          "Reload the current instrument registry", 409)
    grouped = {}
    for item in saved["instruments"]:
        venue, provider = item["venue"], item["provider"]
        check(provider in ("MT5", "KITE", "UPSTOX"), "Unsupported observation provider")
        check(set(item["reasons"]) <= {"CLOSED","UNKNOWN_CALENDAR"},
              "Resolve the blocked instrument before starting", 409)
        declaration = registry.Declaration.model_validate({k:item[k] for k in registry.Declaration.model_fields})
        check(registry.snapshot(conn, declaration, date.fromisoformat(saved["day"])) == item["calendar"],
              "Session hours changed. Refresh the registry", 409)
        grouped.setdefault((provider,venue), []).append({k:item[k] for k in
            ("identity","mapping_version","symbol","scale")})
    check(1 <= sum(map(len, grouped.values())) <= 4, "Use one to four instruments")
    groups = []
    session = uuid4().hex
    for (provider, venue), members in sorted(grouped.items()):
        if provider == "MT5":
            active = conn.execute("SELECT 1 FROM quote_recordings WHERE state='RUNNING'").fetchone()
        else:
            active = conn.execute("""SELECT 1 FROM market_capture WHERE state='RUNNING'
                AND provider=? AND venue=?""", (providers.lane(venue) if provider == "KITE" else provider, venue)).fetchone()
        check(not active, "Stop the bounded recording on this provider and venue first", 409)
        groups.append(dict(provider=provider, venue=venue, members=members,
                           stream_id=digest([session,provider,venue,members])))
    return dict(enabled=True, groups=groups, registry_id=req.registry_id, started_ms=now,
                follow_dates=req.follow_dates)


def change(req):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = read(conn)
        check(old["revision"] == req.revision, "Plan changed. Reload before trying again", 409)
        check(old["enabled"] == (req.action == "STOP"), "Check the active plan", 409)
        now = providers.now()
        new = _start(conn,req,now) if req.action == "START" else dict(old, enabled=False)
        new.pop("revision",None)
        new.update(previous=old["revision"], changed_ms=now, profile=_profile())
        rev = digest([KEY,new])
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",(rev,KEY,now,canonical(new)))
        new["revision"] = rev
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(KEY,canonical(new)))
        from ..event_transitions import plan
        plan(conn,new)
        return new


def window(conn, plan, group, now):
    """Follow the next dated registry only while all pinned mappings still agree."""
    if read(conn)["revision"] != plan["revision"] or not plan["enabled"]:
        return "STOPPED", [], None
    if plan.get("profile") != _profile():
        return "RECONFIRM_PROFILE", [], None
    if now < plan["started_ms"]:
        return "CLOCK_INVALID", [], None
    day = _day(group["venue"],now)
    seed = registry.read(conn, plan["registry_id"])
    if day < seed["day"]:
        return "WAITING_FOR_DATE", [], None
    key = registry.current_id(conn, day)
    if not key:
        if day == seed["day"] or not plan.get("follow_dates"):
            return "REGISTRY_REQUIRED", [], None
        # An explicit later declaration must take precedence over the seed, even
        # if the service was down on the date of that change.
        lower = registry.KIND + "/" + seed["day"]
        last = conn.execute("""SELECT kind FROM desk_report WHERE kind>? AND kind<?
                            ORDER BY kind DESC LIMIT 1""", (lower, registry.KIND + "/" + day)).fetchone()
        prior_day = last[0].split("/")[-1] if last else seed["day"]
        prior = registry.read(conn,registry.current_id(conn,prior_day))
        if prior["created_ms"] > now:
            return "CLOCK_INVALID", [], None
        effective = date.fromisoformat(day)
        listing_id = prior["listings_id"]
        listings = registry._listings(conn,listing_id,effective) if group["venue"] != "FX" else {}
        derived = []
        for row in prior["instruments"]:
            if row["venue"] != group["venue"] or row["provider"] != group["provider"]:
                continue
            model = registry.Declaration.model_validate({k:row[k] for k in registry.Declaration.model_fields})
            derived.append(registry._entry(conn,model,effective,listing_id,listings))
        # Never issue a trading registry from observation-only consent.
        key = digest(["OBSERVATION",prior["id"],day,derived])
        active = dict(instruments=derived,created_ms=prior["created_ms"])
    else:
        active = registry.read(conn,key)
    if day == seed["day"] and key != seed["id"]:
        return "REGISTRY_CHANGED", [], None
    if active["created_ms"] > now:
        return "CLOCK_INVALID", [], None
    members = {item["mapping_version"]: item for item in active["instruments"]}
    items = []
    for pinned in group["members"]:
        item = members.get(pinned["mapping_version"])
        if not item or item["identity"] != pinned["identity"]:
            return "MAPPING_CHANGED", [], None
        model = registry.Declaration.model_validate({k:item[k] for k in registry.Declaration.model_fields})
        hours = registry.snapshot(conn,model,date.fromisoformat(day))
        if hours != item["calendar"]:
            return "CALENDAR_CHANGED", [], None
        if item["reasons"]:
            return item["reasons"][0], [], None
        items.append(item)
    interval = next(((a,b) for a,b in items[0]["calendar"]["segments"] if a <= now < b), None)
    if not interval:
        return "OUTSIDE_SESSION", [], None
    return "OPEN", items, (key, max(interval[0], plan["started_ms"], active["created_ms"]), interval[1])


def inspect(plan, group):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return window(conn, plan, group, providers.now())
