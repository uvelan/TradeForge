"""Typed intent for an unmounted journal. No order, sizing or dispatch capability."""

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from tradeforge import review_journal
from tradeforge.storage_profiles import Profile

from .contracts_v2 import ID, Case, CaseKey, Record, Scope, Stamp
from .evidence_reader_v2 import Publication, current_case

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Decision = Literal["accept", "reject", "defer"]


class Intent(CaseKey):
    scope: Scope
    snapshot_id: ID
    vector: Digest
    key: UUID
    decision: Decision


class Receipt(Record):
    key: UUID
    review_version: Stamp
    decision: Decision


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bindings(case: Case) -> tuple[str, str]:
    """Stable shared head. A subsequent review must not invalidate an exact retry."""
    case = Case.model_validate(case)
    data = case.model_dump(mode="json")
    del data["snapshot"]["principal"], data["review_version"]
    scope = _digest([case.snapshot.profile, data["snapshot"]["scope"], case.portfolio])
    return scope, _digest(data)


def submit(conn, profile: Profile, principal: str, publication: Publication, intent: Intent, clock_ms) -> Receipt:
    """The server supplies principal and current cut. SQL separately enforces the session grant,
    vector, expiry, ownership and version under lock, including for retries.
    """
    intent = Intent.model_validate(intent)
    publication = Publication.model_validate(publication)
    grant = publication.grant
    snap = grant.snapshot
    now = clock_ms()
    if (
        type(now) is not int
        or not snap.scope.cutoff_ms <= now < snap.expires_ms
        or type(principal) is not str
        or principal != snap.principal
        or snap.profile != str(profile.profile)
        or (profile.market == "FX") != (snap.scope.venue == "FX")
        or not grant.enabled
        or not grant.reconciled
        or "case" not in grant.operations
    ):
        raise PermissionError("No current case grant")
    matches = [
        case for case in publication.cases if case.case_id == intent.case_id and case.portfolio == intent.portfolio
    ]
    if len(matches) != 1:
        raise PermissionError("Expected one current case")
    case = matches[0]
    scope, vector = bindings(case)
    if (
        not current_case(case, publication.evidence)
        or intent.version != case.version
        or intent.snapshot_id != snap.id
        or intent.scope != snap.scope
        or intent.vector != vector
        or intent.review_version > case.review_version
    ):
        raise review_journal.ReviewConflict("Refresh case")
    version = review_journal.append(
        conn,
        profile,
        actor=principal,
        scope=scope,
        case_id=case.case_id,
        assessment=case.version,
        expected=intent.review_version,
        displayed=case.review_version,
        vector=vector,
        key=intent.key,
        decision=intent.decision,
        generation=snap.epochs.owner,
        rights=snap.epochs.rights,
        position=snap.position,
        expires_ms=snap.expires_ms,
    )
    return Receipt(key=intent.key, review_version=version, decision=intent.decision)
