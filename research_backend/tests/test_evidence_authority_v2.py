"""Service-free tests for the trusted authentication boundary."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from psycopg.pq import TransactionStatus
from starlette.authentication import AuthCredentials
from starlette.requests import Request

from research_backend.app import evidence_authority_v2 as access
from research_backend.app.contracts_v2 import Epochs, Scope, Snapshot
from research_backend.app.evidence_reader_v2 import Grant
from tradeforge.storage_profiles import Profile


def test_request_cannot_select_an_actor():
    request = Request({"type": "http", "headers": [(b"x-user", b"operator")], "query_string": b"role=operator"})
    assert access.authenticated_actor(request) is None
    request.scope["user"] = SimpleNamespace(identity="alice", is_authenticated=True)
    request.scope["auth"] = AuthCredentials(["other"])
    assert access.authenticated_actor(request) is None
    request.scope["auth"] = AuthCredentials(["evidence:read"])
    assert access.authenticated_actor(request) == "alice"
    request.scope["user"].is_authenticated = False
    assert access.authenticated_actor(request) is None


@pytest.mark.parametrize("market", ["INDIA", "FX"])
def test_scope_actor_and_grant_checked_on_every_request(tmp_path, market):
    profile = Profile(market, uuid4(), "77", tmp_path.resolve() / "data", tmp_path.resolve() / "backup")
    scope = Scope(
        venue="FX" if market == "FX" else "NSE",
        subject="TEST",
        horizon="session" if market == "FX" else "intraday",
        cutoff_ms=10,
    )
    snapshot = Snapshot(
        scope=scope,
        profile=str(profile.profile),
        principal="alice",
        id="cut",
        position=1,
        expires_ms=40,
        epochs=Epochs(**dict.fromkeys(Epochs.model_fields, 1)),
    )
    grant = Grant(
        snapshot=snapshot,
        enabled=True,
        reconciled=True,
        operations=("events",),
        current_sources=("verified",),
        historical_sources=("verified",),
    )
    conn = Mock()
    conn.info.transaction_status = TransactionStatus.IDLE
    conn.transaction.return_value = nullcontext()
    row = conn.execute.return_value.fetchone
    row.return_value = (grant.model_dump_json(),)
    authority = access.SessionAuthority(profile, lambda: nullcontext(conn), uuid4())
    assert authority.current("alice", scope) == grant
    assert authority.current("bob", scope) is None
    assert authority.current("alice", scope.model_copy(update={"subject": "OTHER"})) is None
    for change in (
        {"enabled": False},
        {"reconciled": False},
        {"snapshot": snapshot.model_copy(update={"profile": str(uuid4())})},
    ):
        row.return_value = (grant.model_copy(update=change).model_dump_json(),)
        assert authority.current("alice", scope) is None
    row.return_value = (None,)
    with pytest.raises(PermissionError):
        authority.reader("alice", scope, None, clock_ms=lambda: 21)
    conn.info.transaction_status = TransactionStatus.INTRANS
    with pytest.raises(PermissionError):
        authority.current("alice", scope)
