"""Read-only shadow replay on disposable, synthetic paper bridge stores."""
from copy import deepcopy

import pytest

from research_backend.app import db, shadow_outcomes, shadow_quotes as replay
from research_backend.app.markets import paper_quotes, providers, stream_integrity as proof, stream_store
from scripts.paper_example import Example


@pytest.fixture
def book(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"bridge.db")
    db.initialize()
    sample = Example(["EURUSD","GBPUSD","NSE"])
    monkeypatch.setattr(providers,"now",lambda:sample.now)
    for name in ("env","client","read"):
        monkeypatch.setattr(providers,name,lambda *a,**k:pytest.fail("Provider access attempted"))
    sample.setup()
    sample.warm()
    yield sample
    for name in ("market_ticket","market_ticket_event","market_quote","paper_audit"):
        assert not db.rows(f"SELECT * FROM {name}")


def snapshot(book, symbol="EURUSD"):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return paper_quotes.read(conn,book.config.revision,book.ids[symbol],book.now)["pin"]


def load(book,pin,*,symbol="EURUSD",at=None,end=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        prior = conn.total_changes
        rows = replay.load(conn,pin,book.ids[symbol],book.now if end is None else end,book.now if at is None else at)
        assert conn.total_changes == prior
        return rows


def test_multi_symbol_prefix_boundaries_depth_and_known_publication_time(book):
    pin, cash = snapshot(book), snapshot(book,"NSE")
    start = book.now
    original = deepcopy(pin)
    assert pin["seq"] == pin["quote_seq"]+1
    assert load(book,pin) == []
    book.now += 500
    book.append([(start+d,dict(EURUSD=110000+d,GBPUSD=125000,NSE=10000+d)) for d in (100,200,300,400)])
    published = book.now
    assert not load(book,pin,at=published-1) and not load(book,pin,end=published-1)
    rows = load(book,pin)
    assert [r["seq"] for r in rows] == [pin["seq"]+i for i in (1,3,5,7)]
    assert [r["observed_ms"]-start for r in rows] == [100,200,300,400]
    assert all(r["identity"] == book.ids["EURUSD"] and r["published_ms"] == published for r in rows)
    cash_rows = load(book,cash,symbol="NSE")
    assert len(cash_rows) == 4 and all(r["buy_qty"] == r["sell_qty"] == 500 for r in cash_rows)
    book.tick()
    assert load(book,pin,end=published) == rows and load(book,pin,at=published) == rows
    assert len(load(book,pin)) == 5 and original == pin


def test_resolver_observes_realistic_bid_ask_and_skips_nonmatching_events(book):
    at = book.now
    pin = snapshot(book)
    book.tick({"EURUSD":110040,"GBPUSD":125000})
    book.tick({"GBPUSD":120000})
    book.tick({"EURUSD":110350})
    rows = load(book,pin)
    plan = dict(identity=book.ids["EURUSD"], venue="FX", side="BUY", quantity=1000,
                decision_ms=at, latency_ms=250, expires_ms=at+1000, deadline_ms=at+2000,
                stop=109945, target=110345, cost=14, after_seq=pin["seq"], source_id=pin["source_id"])
    outcome = shadow_outcomes.resolve(plan,rows,at_ms=book.now)
    assert (outcome["status"],outcome["entry"],outcome["exit"],outcome["net"]) == (
        "MISSED_WINNER",110045,110350,291)
    assert shadow_outcomes.resolve(plan,rows,at_ms=book.now-1)["status"] == "PENDING"


def test_duplicate_only_publications_preserve_original_quote_stamp_and_exact_pin(book):
    original = snapshot(book)
    start = book.now
    book.now += 100
    book.append([(start,book.prices)])
    later = snapshot(book)
    assert later["checkpoint"] != original["checkpoint"]
    assert later["seq"] == original["seq"] and later["published_ms"] == original["published_ms"]
    assert later["cursor"] > original["cursor"]
    book.tick()
    assert load(book,later) == load(book,original)
    with pytest.raises(ValueError):
        load(book,dict(original,checkpoint=later["checkpoint"]))
    with pytest.raises(ValueError):
        load(book,later,at=start)


def test_retains_gaps_and_revisions_in_same_utc_publication(book):
    pin = snapshot(book)
    book.tick()
    book.append([(book.now,dict(EURUSD=114035))])
    stream = pin["stream_id"]
    generation, cursor = book.books[stream]
    gap = dict(identity=book.ids["EURUSD"],kind="GAP",observed_ms=book.now,
               received_ms=book.now,ordinal=1,reason="RESTART_GAP")
    stream_store.append(stream,"1"*32,generation,expected_cursor=cursor,cursor=cursor,rows=[gap])
    result = load(book,pin)
    assert [r["kind"] for r in result] == ["QUOTE","REVISION","GAP"]
    assert result[1]["previous_seq"] == result[0]["seq"]
    assert result[2]["reason"] == "RESTART_GAP"
    assert {r["published_ms"] for r in result} == {book.now}


def test_different_generation_after_cutoff_cannot_modify_a_historical_review(book):
    pin = snapshot(book)
    stream = pin["stream_id"]
    book.tick()
    cutoff = book.now
    frozen = load(book,pin)
    generation,cursor = book.books[stream]
    stream_store.release(stream,"1"*32,generation)
    book.now += 10
    changed = stream_store.claim(stream,"1"*32)["generation"]
    assert changed > generation
    book.books[stream] = changed,cursor
    assert load(book,pin,end=cutoff) == frozen
    claim_at = book.now
    assert load(book,pin,end=claim_at) == frozen
    book.now += 1
    stream_store.heartbeat(stream,"1"*32,changed)
    assert load(book,pin,end=claim_at) == frozen
    # Even a duplicate-only publication in the new generation breaks the link.
    book.append([(cutoff,book.prices)])
    switch = book.now
    assert load(book,pin,end=claim_at) == frozen
    with pytest.raises(ValueError):
        load(book,pin,end=switch)
    book.tick()
    with pytest.raises(ValueError):
        load(book,pin,end=switch)
    assert load(book,pin,end=cutoff) == frozen


def test_wrong_identity_pin_or_clock_rejected_without_underlying_error_text(book):
    pin = snapshot(book)
    with db.transaction() as conn:
        assert not conn.in_transaction
        with pytest.raises(ValueError):
            replay.load(conn,pin,book.ids["EURUSD"],book.now,book.now)
    with pytest.raises(ValueError):
        load(book,pin,symbol="GBPUSD")
    for field in ("stream_id","source_id","checkpoint","generation","cursor","quote_seq","seq","published_ms"):
        value = "f"*64 if type(pin[field]) is str else pin[field]-1
        with pytest.raises(ValueError,match="Shadow quote evidence unavailable"):
            load(book,dict(pin,**{field:value}))
    with pytest.raises(ValueError):
        load(book,pin,at=book.now-1)
    with pytest.raises(ValueError):
        load(book,pin,end=True)


def test_bounded_across_peers_and_never_returns_a_partial_publication(book,monkeypatch):
    assert replay.LIMIT == 8192
    monkeypatch.setattr(replay,"LIMIT",2)
    pin = snapshot(book)
    book.tick()
    end = book.now
    # The first two global rows contain exactly one EURUSD tick.
    assert len(load(book,pin)) == 1
    book.tick()
    assert len(load(book,pin,end=end)) == 1
    with pytest.raises(ValueError):
        load(book,pin)


def test_offset_index_damage_fails_instead_of_producing_a_truncated_tail(book):
    pin = snapshot(book)
    book.tick()
    end = book.now
    book.tick()
    stream = pin["stream_id"]
    with db.transaction() as conn:
        conn.execute("DELETE FROM desk_policy WHERE key=?",(proof.block_key(stream,pin["seq"]+3),))
    assert len(load(book,pin,end=end)) == 1
    with pytest.raises(ValueError,match="Shadow quote evidence unavailable"):
        load(book,pin)


def test_block_creation_stamp_must_match_the_feature_head(book,monkeypatch):
    pin = snapshot(book)
    book.tick()
    # Intercept the storage read in memory. The append-only tables remain intact.
    original = replay._stamps
    def delayed(conn, stream, stamps):
        original(conn,stream,{key:stamp+1 for key,stamp in stamps.items()})
    monkeypatch.setattr(replay,"_stamps",delayed)
    with pytest.raises(ValueError):
        load(book,pin)


def test_paged_duplicate_history_and_filtered_stream_sequence(book,monkeypatch):
    monkeypatch.setattr(replay,"PAGE",2)
    pin = snapshot(book)
    for _ in range(5):
        book.tick({"GBPUSD":150000})
    assert not load(book,pin)
    book.tick({"EURUSD":110050})
    rows = load(book,pin)
    assert len(rows)==1 and rows[0]["seq"] == pin["seq"]+6


@pytest.mark.parametrize("empty", [True,False])
def test_quotes_and_certified_silence_cannot_exceed_their_publication_cursor(book,empty):
    pin = snapshot(book)
    stream = pin["stream_id"]
    generation,cursor = book.books[stream]
    book.now += 500
    row = dict(identity=book.ids["EURUSD"],source_id=pin["source_id"],received_ms=book.now,ordinal=0)
    if empty:
        row.update(kind="GAP",reason="NO_TICKS",observed_ms=cursor,start_ms=cursor,end_ms=book.now)
    else:
        row.update(kind="QUOTE",observed_ms=book.now,bid=110050,ask=110055)
    stream_store.append(stream,"1"*32,generation,expected_cursor=cursor,cursor=book.now-1,rows=[row])
    with pytest.raises(ValueError,match="Shadow quote evidence unavailable"):
        load(book,pin)


def test_full_empty_mt5_poll_can_supply_expiry_evidence(book):
    pin = snapshot(book)
    stream = pin["stream_id"]
    generation,cursor = book.books[stream]
    book.now += 500
    row = dict(identity=book.ids["EURUSD"],source_id=pin["source_id"],received_ms=book.now,ordinal=0,
               kind="GAP",reason="NO_TICKS",observed_ms=cursor,start_ms=cursor,end_ms=book.now)
    stream_store.append(stream,"1"*32,generation,expected_cursor=cursor,cursor=book.now,rows=[row])
    rows = load(book,pin)
    plan = dict(identity=book.ids["EURUSD"],venue="FX",side="BUY",quantity=1000,
                decision_ms=cursor,latency_ms=100,expires_ms=cursor+300,deadline_ms=cursor+1000,
                stop=109945,target=110345,cost=14,after_seq=pin["seq"],source_id=pin["source_id"])
    assert shadow_outcomes.resolve(plan,rows,at_ms=book.now)["status"] == "FILL_FAILURE"
