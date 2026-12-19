"""Controlled cut-point failures. Run as a dedicated, offline verification process.

The authentication test reaches the stream binding guard with a fake in-memory
session. The model is an optional explanation source only. Its manifest and
output are fixtures. Neither one is ever connected to an order path.
"""
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from .qualification_sessions import (
    POLICY, QualificationError, START, _audit, _blocked, _check, _clock, _digest, _expect, _fixture,
    _ms, _pulse,
)


def _auth():
    from research_backend.app.markets import providers, stream_sources

    expiry = _ms(_clock(START, "05:00"))
    stamp = expiry-1

    def bind(expected=None):
        return stream_sources._cash_binding("KITE", "NSE", expected)

    def refuse(old, code):
        try:
            bind(old)
        except stream_sources.SourceError as exc:
            _expect(exc.code == code and str(exc) == code and not exc.retryable, "AUTH_REASON")
        else:
            raise QualificationError("AUTH_ACCEPTED")

    # providers.env consults these two disposable process-local overrides before
    # any environment lookup. Never load an operator's desktop credential cache.
    with (patch.object(providers, "_kite", SimpleNamespace(api_key="fixture")),
          patch.object(providers, "_token", "fictional-initial"),
          patch.object(providers, "_token_expiry", expiry),
          patch.object(providers, "now", lambda: stamp),
          patch.object(providers, "client", _blocked),
          patch.object(providers, "read", _blocked),
          patch.object(providers, "load_kite", _blocked)):
        first = bind()
        _expect(bind(first) == first, "AUTH_INITIAL")
        stamp = expiry
        refuse(first, "LOGIN_REQUIRED")
        stamp += 1
        refuse(first, "LOGIN_REQUIRED")
        providers._token = "fictional-renewal"
        providers._token_expiry = stamp+60000
        refuse(first, "BINDING_CHANGED")
        renewed = bind()
        _expect(renewed != first and bind(renewed) == renewed, "AUTH_RENEWAL")
    return _check("AUTH_EXPIRY", degraded="LOGIN_REQUIRED", old_pin="BINDING_CHANGED",
                  recovered="NEW_BINDING", scope="KITE_LOCAL_EXPIRY")


def _account(name):
    from research_backend.app import paper_ledger

    return paper_ledger.audit(name)


def _peer(example):
    from research_backend.app import db, paper_desk, strategy_dispatch as dispatch
    from research_backend.app.evaluation_pool import Pool
    from research_backend.app.markets import feature_checks, paper_quotes
    from research_backend.app.paper_budget import Blocked

    main, peer = example.ids["AUDUSD"], example.ids["EURUSD"]
    request = feature_checks.Request(revision=example.config.revision, primary=main,
                                     peers=[peer], frame="M1", lookback=3)
    pool = Pool()

    def probe(stale):
        cuts = {}
        with db.transaction() as conn:
            conn.execute("BEGIN")
            data = feature_checks.assess(conn, request, example.now)
            check = data["assessment"]
            _expect(data["order_authority"] is False and check["primary"]["ready"], "PRIMARY_DEGRADED")
            for identity in (main, peer):
                try:
                    view = paper_quotes.read(conn, request.revision, identity, example.now)
                except Blocked as exc:
                    _expect(stale and identity == peer and str(exc) == "STALE", "PEER_BOOK")
                else:
                    cuts[identity] = dispatch.freeze(view)
        rules = {main: [dispatch.Rule("WITH_PEER", peer=peer)]}
        if peer in cuts:
            rules[peer] = []
        batch = dispatch.evaluate(pool, cuts, rules)
        decision = batch["decisions"][main]
        _expect(batch["order_authority"] is False, "PEER_AUTHORITY")
        if stale:
            _expect(not check["ready"] and "PEER_STALE" in check["reasons"]
                    and check["features"] is None and peer not in cuts, "STALE_NOT_BLOCKED")
            _expect(not batch["order"] and decision["side"] is None, "STALE_SIGNAL")
        else:
            _expect(check["ready"] and check["features"] and batch["order"] == [main]
                    and decision["side"] == "BUY", "PEER_RECOVERY")
        return decision["reason"]

    try:
        first = probe(False)
        example.tick({"AUDUSD": 110040}, delay=10001)
        blocked = probe(True)
        example.tick()
        _expect(probe(False) == first, "PEER_CHANGED")
    finally:
        pool.close()
    account = _account(paper_desk.FX)
    _expect(not account["positions"] and not account["pending"] and not account["episodes"],
            "STUDY_MUTATED_BOOK")
    return _check("STALE_PEER", degraded="PEER_STALE", decision=blocked, recovered=first,
                  scope="REQUIRED_PEER_STUDY", orders=0)


def _transport(example):
    from research_backend.app import paper_desk
    from research_backend.app.markets import stream_store

    key = "AUDUSD"
    _expect(_pulse(example)[key]["status"] == "RESERVED", "NO_RESERVATION")
    example.tick()
    _expect(_pulse(example)[key]["status"] == "OPEN", "NO_EXPOSURE")
    stream, = example.books
    gen, cursor = example.books[stream]
    before = _account(paper_desk.FX)
    stream_store.release(stream, "1"*32, gen)
    example.now += 1
    for _ in range(2):
        row = _pulse(example)[key]
        _expect(row["status"] == "UNPRICED" and row["reason"] == "TRANSPORT_UNAVAILABLE"
                and row["quantity"] == 1000 and row["wins"] == 0, "LOST_EXPOSURE")
    unpriced = _account(paper_desk.FX)
    _expect(unpriced["cash"] == before["cash"] and not unpriced["episodes"]
            and not unpriced["pending"] and len(unpriced["positions"]) == 1
            and next(iter(unpriced["positions"].values()))["unpriced"], "UNPRICED_RECONCILIATION")
    next_owner = stream_store.claim(stream, "1"*32)
    _expect(next_owner["generation"] == gen+1 and next_owner["cursor"] == cursor, "TRANSPORT_FENCE")
    example.books[stream] = gen+1, cursor
    _expect(_pulse(example)[key]["status"] == "UNPRICED", "OLD_MARK_FILLED")
    example.tick({"AUDUSD": 109946})
    closed = _pulse(example)[key]
    _expect(closed["status"] == "CLOSED" and closed["reason"] == "UNRESOLVED"
            and closed["quantity"] == 0 and closed["net"] == -109, "PROTECTION_FAILED")
    _pulse(example)
    account = _account(paper_desk.FX)
    _expect(not account["positions"] and not account["pending"] and len(account["episodes"]) == 1
            and account["cash"] == account["account"]["capital"]-109, "DUPLICATE_REDUCTION")
    return _check("TRANSPORT_DROP", degraded=row["status"], reason=row["reason"],
                  recovered=closed["status"], trigger=closed["reason"], net_usd_cents=closed["net"],
                  scope="STREAM_LEASE_RELEASE", quantity_during_outage=row["quantity"])


def _model():
    from research_backend.app import agent_explain, agent_rank
    from scripts import benchmark_agent_explanations as local

    expected = "a"*64
    manifest = dict(name=local.MODEL, digest="b"*64,
                    details=dict(quantization_level="Q4_K_M", parameter_size="7B"))
    with patch.object(local, "local", return_value=dict(models=[manifest])):
        try:
            local.verify(11434, expected)
        except ValueError as exc:
            _expect(str(exc) == "Local model missing or changed", "MODEL_REASON")
        else:
            raise QualificationError("MODEL_PIN_ACCEPTED")
        manifest["digest"] = expected
        _expect(local.verify(11434, expected)["digest"] == expected, "MODEL_PIN_RECOVERY")

    report = agent_rank.example("INDIA")
    trusted = agent_explain.build(report)
    _expect(trusted["mode"] == "SYNTHETIC" and trusted["order_authority"] is False
            and trusted["promotion_authority"] is False, "MODEL_AUTHORITY")
    claim = trusted["claims"][0]
    answer = dict(claim_id=claim["id"], citation=claim["citations"][0])
    try:
        agent_explain.validate(json.dumps(answer | {"citation": "0"*64}), claim)
    except ValueError as exc:
        _expect(str(exc) == "Unverified model reference", "MODEL_OUTPUT_REASON")
    else:
        raise QualificationError("MODEL_OUTPUT_ACCEPTED")
    _expect(agent_explain.build(report) == trusted
            and agent_explain.validate(json.dumps(answer), claim) == answer, "MODEL_RECOVERY")
    return _check("FAILED_MODEL", degraded="DIGEST_MISMATCH", response="CITATION_REJECTED",
                  recovered="VERIFIED_REFERENCE", scope="SYNTHETIC_EXPLANATION", promotion_authority=False)


def _evaluator(example):
    from research_backend.app import paper_desk, paper_runtime, strategy_dispatch

    owners = {g["stream_id"]: ("1"*32, example.books[g["stream_id"]][0])
              for g in example.groups if g["venue"] == "FX"}
    paper_runtime.tick(owners)
    example.tick()
    paper_runtime.tick(owners)
    _expect(len(_account(paper_desk.FX)["positions"]) == 1, "EVALUATOR_EXPOSURE")
    example.tick({"AUDUSD": 109946, "NSE": 10200})
    observed = []

    def fail(pool, views):
        observed.append(_account(paper_desk.FX))
        raise TimeoutError

    with patch.object(strategy_dispatch, "configured", fail):
        blocked = _pulse(example)["NSE"]
    _expect(len(observed) == 1 and not observed[0]["positions"] and len(observed[0]["episodes"]) == 1
            and observed[0]["episodes"][0]["native_net"] == -109, "PROTECTION_LATE")
    _expect(blocked["reason"] == "EVALUATOR_UNAVAILABLE" and blocked["attempts"] == 0
            and not _account(paper_desk.CASH)["pending"], "EVALUATOR_RISK")
    recovered = _pulse(example)["NSE"]
    _expect(recovered["status"] == "RESERVED" and recovered["attempts"] == 1, "EVALUATOR_RETRY")
    example.tick()
    _expect(_pulse(example)["NSE"]["status"] == "OPEN", "EVALUATOR_OPEN")
    example.tick({"NSE": 10510})
    _expect(_pulse(example)["NSE"]["wins"] == 1, "EVALUATOR_CLOSE")
    return _check("FAILED_EVALUATOR", degraded=blocked["reason"], recovered=recovered["status"],
                  protection_before_failure=True, scope="PAPER_STRATEGY_TIMEOUT")


def _replay():
    with TemporaryDirectory(prefix="tf-fault-") as folder:
        root = Path(folder)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("TRADEFORGE_")}
        clean.update(LOCALAPPDATA=folder, TRADEFORGE_STORAGE=folder, TRADEFORGE_DATA_DIR=str(root / "research"))
        with (patch.dict(os.environ, clean, clear=True),
              patch.object(socket.socket, "connect", _blocked),
              patch.object(socket, "getaddrinfo", _blocked)):
            checks = [_auth(), _model()]
            inputs = dict(day=str(START), policy=POLICY, case="INDIA", binding="KITE",
                          expired_ms=_ms(_clock(START, "05:00")), streams={})
            for name, probe, symbols in (
                ("peer", _peer, ("AUDUSD", "EURUSD")),
                ("transport", _transport, ("AUDUSD",)),
                ("evaluator", _evaluator, ("AUDUSD", "NSE")),
            ):
                with _fixture(root / name, symbols) as example:
                    checks.append(probe(example))
                    inputs["streams"][name] = _audit(example)
    return dict(status="PASS", mode="SYNTHETIC", order_authority=False, checks=checks,
                input_digest=_digest(inputs),
                timeline_digest=_digest(checks), limitations=["DISPOSABLE_SQLITE", "NO_REAL_FEED",
                "NO_CREDENTIAL_STORE", "NO_MODEL_INFERENCE", "NO_EXTERNAL_DELIVERY"])


def run():
    """Return sanitized evidence or a fixed failure label. No operator input accepted."""
    try:
        return _replay()
    except QualificationError:
        raise
    except Exception:
        raise QualificationError("FAULT_REPLAY_FAILED") from None


def main():
    try:
        result = run()
    except QualificationError as exc:
        result = dict(status="FAIL", mode="SYNTHETIC", order_authority=False, reason=str(exc))
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
