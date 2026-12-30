"""Synthetic FX paper receipts. No profiles, service, or archived runs required."""
import csv
import io
import json

import pytest

from research_backend.app.replay.receipts import reconcile

EXITS = "protection/verified-exits.csv"
RECON = "reconciliation.csv"
FOLDER = {"Original": "fx-comparison", "V3": "fx-overnight"}


def _csv(fields, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fields.split())
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def _raw(bundle):
    data = {name: json.dumps(value).encode() for name, value in bundle.items() if not name.endswith(".csv")}
    data[RECON] = _csv("family book matches fills closures gross cost net diff open pending unsettled", bundle[RECON])
    data[EXITS] = _csv("family book pair side quantity entered_ist exit_quote_ist exit_posted_ist trigger "
                       "gross_cents fees_cents net_cents", bundle[EXITS])
    return data


def _quote(ms, bid):
    return dict(provider_symbol="PUBLIC", identity="private-instrument", mapping_version="sample", provider="sample",
                observed_ms=ms, received_ms=ms+1, bid=bid, ask=bid+1, transport="CONNECTED")


def _book():
    account = dict(currency="USD", capital=5000)
    state = dict(mode="PAPER", positions={}, pending={}, unsettled=[], risk_held=0, capital_held=0,
                 cash=5000, account=account, native_net={"USD": 0}, episodes=[])
    return dict(actions=[], state=state, counters={}, events=[])


def _reserve(book, direct, kind):
    recovery = kind == "recovery"
    closed = kind in ("stop", "recovery")
    side = "SELL" if recovery else "BUY"
    rid = "private-reservation"
    proposal = dict(quote=_quote(100, 1000), quantity=1000, side=side, registry_id="sample", slippage=1,
                    fee_per_side=2, expires_ms=900, stop=1099 if recovery else 902)
    result = dict(reservation=rid, status="RESERVED", risk=105, side=-1 if recovery else 1,
                  entry=999 if recovery else 1002)
    order = dict(action="RESERVE", close_ms=50, at=110, data=proposal, result=result)
    if direct:
        order.update(setup_id="private-setup", evidence=dict(reservation=rid))
    book["actions"].append(order)
    counter = dict(started_ms=110, finished_ms=410 if closed else 210,
                   net=-104 if closed else None, trigger=("UNRESOLVED" if recovery else "STOP") if closed else None)
    book["counters"]["private-instrument"] = dict(reservations={rid: counter})

    def append(command, at, data, status, **details):
        result = dict(status=status, **details)
        if status != "REJECTED":
            result["reservation"] = rid
        book["actions"].append(dict(action=command, at=at, data=dict(reservation=rid, **data), result=result))

    entry = dict(fill_id="private-entry", action="ENTRY", quote=_quote(200, 1000), fee=2,
                 quantity=1000, price=result["entry"])
    if not closed:
        if kind == "RISK_INCREASE":
            entry.update(quote=_quote(200, 1001), price=1003)
            append("FILL", 210, entry, "REJECTED", reason=kind)
        else:
            book["events"].append(dict(at=210, symbol="PUBLIC", status="CANCELLED", reason=kind))
        append("CANCEL", 210, {}, "CANCELLED")
        return
    append("FILL", 210, entry, "OPEN", native_delta=-2, cash_delta=-2, episode_net=-2, remaining=1000)
    if recovery:
        append("UNPRICE", 310, {}, "UNPRICED")
    end = dict(fill_id="private-exit", action="EXIT", quote=_quote(400, 1097 if recovery else 903),
               fee=2, quantity=1000, price=1099 if recovery else 902)
    append("FILL", 410, end, "CLOSED", native_delta=-102, cash_delta=-102, episode_net=-104, remaining=0)
    episode = dict(reservation=rid, final_fill="private-exit", opened_ms=200, closed_ms=400,
                   native_net=-104, native_currency="USD", identity="private-instrument")
    book["state"].update(episodes=[episode], cash=4896, native_net={"USD": -104})


def _bundle(kind="stop"):
    closed = int(kind in ("stop", "recovery"))
    deadline = dict(cutoff="1970-01-01T00:00:01+00:00", last_in_window={})
    bundle = {"launch.json": dict(run="private-run", registry="sample"), "deadline.json": deadline,
              RECON: [], EXITS: []}
    for family, folder in FOLDER.items():
        direct = family == "V3"
        books = {arm: _book() for arm in ("ABCDEFGHIJKL" if direct else "ABCDEF")}
        _reserve(books["A"], direct, kind)
        facts = dict(symbol="PUBLIC", close_ms=50, side="SELL" if kind == "recovery" else "BUY", quote_ms=60)
        bundle[family] = dict(version=3 if direct else 2, run="private-run", diagnostic_only=True,
                              order_authority=False, started_ms=10, updated_ms=500, status="STOPPED",
                              books=books, config=dict(registry_id="sample"),
                              reviews={"private-setup": dict(facts=facts, at=80)})
        deadline["last_in_window"][folder] = dict(phase="STOPPED", orders=1, fills=closed,
                                                 closures=closed, rejected=int(kind == "RISK_INCREASE"))
        for arm in books:
            n = closed if arm == "A" else 0
            bundle[RECON].append(dict(family=folder, book=arm, matches=True, fills=n, closures=n, gross=-100*n,
                                      cost=4*n, net=-104*n, diff=0, open=0, pending=0, unsettled=0))
        if kind == "recovery":
            bundle[EXITS].append(dict(family=folder, book="A", pair="PUBLIC", side="SELL", quantity=1000,
                                      entered_ist="05:30:00.200", exit_quote_ist="05:30:00.400",
                                      exit_posted_ist="05:30:00.410", trigger="UNRESOLVED",
                                      gross_cents=-100, fees_cents=4, net_cents=-104))
    return bundle


@pytest.mark.parametrize(("kind", "key"), [("stop", "stops"), ("recovery", "recovered"),
                                          ("RISK_INCREASE", "risk_rejects"), ("STALE", "other_cancels")])
def test_native_lifecycle(kind, key):
    raw = _raw(_bundle(kind))
    output = reconcile(raw)
    assert output == reconcile(dict(reversed(list(raw.items()))))
    assert "private-" not in json.dumps(output)
    assert output["totals"][key] == 2
    trade = kind in ("stop", "recovery")
    assert output["totals"]["formations"] == int(trade)
    assert "net_cents" not in output["totals"]
    assert output["books"][0]["net_cents"] == -104 * trade
    assert output["reservations"] == [dict(family=family, legacy_id="A", parent="P01", link=link, outcome=kind,
                                          net_cents=-104 if trade else None)
                                      for family, link in (("Original", "inferred"), ("V3", "direct"))]


@pytest.mark.parametrize("change", [
    lambda b: b["actions"].insert(1, b["actions"][0]),
    lambda b: b["actions"][-1]["data"].update(fill_id="private-entry"),
    lambda b: b["actions"][-1]["result"].update(reservation="private-other"),
    lambda b: b["actions"][-1].update(action="CANCEL"),
    lambda b: b["actions"].pop(2),
    lambda b: b["actions"].insert(2, b["actions"][2]),
    lambda b: b["actions"][2].update(at=400),
    lambda b: b["actions"][1].update(at=109),
    lambda b: b["actions"][1]["data"]["quote"].update(received_ms=211),
    lambda b: b["actions"][1]["data"]["quote"].update(observed_ms=True),
    lambda b: b["actions"][1]["data"].update(price=900),
    lambda b: b["actions"][-1]["result"].update(cash_delta=1),
    lambda b: b["state"]["episodes"].clear(),
    lambda b: b["state"]["episodes"][0].update(final_fill="private-other"),
    lambda b: b["state"].update(risk_held=None),
    lambda b: b["state"].update(cash=5000),
    lambda b: b["state"].update(positions={"private": {}}),
    lambda b: b["counters"].update(extra=b["counters"]["private-instrument"]),
])
def test_invalid_commands_and_book_receipts(change):
    bundle = _bundle("recovery")
    change(bundle["Original"]["books"]["A"])
    with pytest.raises(ValueError) as error:
        reconcile(_raw(bundle))
    assert "private" not in str(error.value)


@pytest.mark.parametrize("change", [
    lambda b: b["Original"].update(version=3),
    lambda b: b["V3"].update(order_authority=True),
    lambda b: b["V3"]["books"]["A"]["actions"][0].update(setup_id="private-other"),
    lambda b: b["Original"]["reviews"].update(extra=b["Original"]["reviews"]["private-setup"]),
    lambda b: b["deadline.json"].update(cutoff="1970-01-01T00:00:01"),
    lambda b: b["deadline.json"]["last_in_window"]["fx-overnight"].update(fills=2),
    lambda b: b[RECON].append(b[RECON][0]),
    lambda b: b[RECON][0].update(cost=3),
    lambda b: b[EXITS].pop(),
    lambda b: b[EXITS][0].update(exit_quote_ist="05:30:00.401"),
])
def test_invalid_joins_and_external_receipts(change):
    bundle = _bundle("recovery")
    change(bundle)
    with pytest.raises(ValueError):
        reconcile(_raw(bundle))


@pytest.mark.parametrize("expiry", [None, "900", True, 900.0, 109, 110])
def test_cancelled_reservation_requires_valid_future_expiry(expiry):
    bundle = _bundle("STALE")
    bundle["Original"]["books"]["A"]["actions"][0]["data"]["expires_ms"] = expiry
    with pytest.raises(ValueError):
        reconcile(_raw(bundle))


def test_untrusted_cancellation_text_is_never_exported():
    with pytest.raises(ValueError, match="^unknown cancellation$"):
        reconcile(_raw(_bundle("private-text")))


def test_shared_reconciliation_accepts_only_known_non_fx_rows():
    bundle = _bundle()
    expected = reconcile(_raw(bundle))
    for venue in ("NSE", "BSE"):
        bundle[RECON].append(dict(bundle[RECON][-1], family=venue, book=""))
    assert reconcile(_raw(bundle)) == expected
    bundle[RECON][-1]["book"] = "A"
    with pytest.raises(ValueError, match="unmatched reconciliation"):
        reconcile(_raw(bundle))


def test_duplicate_json_keys_and_malformed_csv():
    raw = _raw(_bundle())
    for key, text in [("launch.json", b'{"run":"private","run":"private"}'),
                      (RECON, b"book," + raw[RECON]), (EXITS, b"")]:
        with pytest.raises(ValueError):
            reconcile({**raw, key: text})
