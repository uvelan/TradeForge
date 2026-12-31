"""Read a cancelled V3.1 capture as inert bytes. No runtime, accounts or provider."""

import argparse
import json
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from ..receipts._checks import check, clock, cutoff_ms, document, integer, stamp
from ..venues import INDIA
from .frozen_ledger import BOOKS, chronology, ledger

HOUR = 3_600_000
MINUTE = 60_000
LEGACY_GAP_MS = 2500


def digest(raw):
    return sha256(raw).hexdigest()


def capture(review, fx, india):
    files = {}
    for prefix, folder, names in (
        ("review", review, ["cutoff.json", "native.json"]),
        ("fx", fx, ["window.json", "status.json", "hour-*.json", "decisions-*.jsonl", "tape-*.jsonl"]),
        ("india", india, ["window.json", "status.json", "events.jsonl", "hour-*.json"]),
    ):
        for pattern in names:
            for path in sorted(folder.glob(pattern)):
                check(path.is_file() and not path.is_symlink(), "unexpected receipt")
                files[prefix + "/" + path.name] = path.read_bytes()
    return files


def fingerprint(files):
    hashes = {name: digest(data) for name, data in sorted(files.items())}
    return digest(json.dumps(hashes, sort_keys=True).encode()), hashes


def lines(data):
    check(data.endswith(b"\n"), "truncated stream")
    for number, line in enumerate(data.splitlines(keepends=True), 1):
        yield number, document(line), line


def _fx_tape(files, start, tail_hour):
    for n in range(1, tail_hour + 1):
        lower = start + (n - 1) * HOUR
        for _, row, _ in lines(files[f"fx/tape-{n:02}.jsonl"]):
            check(lower <= clock(row["at"]) < lower + HOUR, "tape interval")
            yield row


def _extend(spans, t):
    if not spans or spans[-1][1] // 1000 + 1 != t // 1000:
        spans.append([t, t])
    else:
        spans[-1][1] = t


def collection(rows, window, roll, cutoff):
    start = window["start"]
    previous, since = start - 1, start
    pairs = window["policy"]["pairs"]
    last, loss, samples, spans = {}, defaultdict(int), {}, []
    usable = {}
    continuous = []
    continuous_since = None
    previous_slot = None
    counts = Counter(continuous_ready=0)
    for r in rows:
        t = clock(r["at"])  # collector timestamps the returned sample, not the request
        check(previous < t <= cutoff and t >= start, "poll order")
        gap = t - previous > LEGACY_GAP_MS
        previous = t
        current = {}
        for pair in pairs:
            point = r.get("q", {}).get(pair) if r.get("ok") is True else None
            if point:
                observed, bid, ask = map(integer, point)
                prior = last.get(pair)
                valid = (
                    not gap
                    and not roll <= t < roll + 5 * MINUTE
                    and start <= observed <= t
                    and t - observed <= 10000
                    and observed > loss[pair]
                    and 0 < bid <= ask < 200000
                    and (
                        not prior
                        or observed > prior["observed_ms"]
                        or (observed, bid, ask) == (prior["observed_ms"], prior["bid"], prior["ask"])
                    )
                )
                if valid:
                    current[pair] = observed
                    usable[pair] = dict(observed_ms=observed, received_ms=t, bid=bid, ask=ask)
                    if not prior or observed > prior["observed_ms"]:
                        last[pair] = dict(observed_ms=observed, received_ms=t, bid=bid, ask=ask)
                    continue
            since = loss[pair] = t
        if not r.get("polled", True):
            continue
        check(t // 1000 not in samples, "duplicate slot")
        samples[t // 1000] = (t, current)
        fresh = len(current) == len(pairs)
        # The registered detector tolerated short gaps. Separately measure
        # uninterrupted fresh sampling without changing the historical books.
        if not fresh:
            continuous_since = None
        elif continuous_since is None or previous_slot != t // 1000 - 1:
            continuous_since = t
        previous_slot = t // 1000
        counts["contacts"] += int(r["ok"] is True)
        counts["healthy"] += int(fresh)
        if roll - 5 * MINUTE <= t < roll + 5 * MINUTE or t >= window["entry_cutoff"]:
            state = "rollover_or_cutoff"
        elif not fresh:
            state = "unavailable"
        elif t - since < MINUTE:
            state = "waiting"
        else:
            state = "feed_ready"
        counts[state] += 1
        if state == "feed_ready":
            _extend(spans, t)
            if continuous_since is not None and t - continuous_since >= MINUTE:
                counts["continuous_ready"] += 1
                _extend(continuous, t)
    expected = (cutoff - start) // 1000 + 1
    return (
        dict(
            counts,
            polls=len(samples),
            expected=expected,
            gaps=expected - len(samples),
            last_distinct=last,
            last_usable=usable,
            legacy_gap_ms=LEGACY_GAP_MS,
            ready_samples_ms=spans,
            continuous_samples_ms=continuous,
            last_poll_ms=previous,
        ),
        dict(samples.values()),
    )


def _states(record):
    counts = record["states"]
    check(
        isinstance(counts, dict)
        and set(counts) <= {"MISSING", "WARMUP", "NO_SIGNAL", "DETECTED"}
        and all(integer(n) >= 0 for n in counts.values()),
        "boundary counts",
    )
    return counts


def decisions(files, hashes, window, cut, cutoff):
    hours = cut["completed_fx"]["verified"]
    partial = cut["partial"]
    check(0 < hours < 24 and partial["hour"] == hours + 1, "invalid tail")
    check(
        sum(k.startswith("fx/hour-") for k in files) == hours
        and sum(k.startswith("fx/tape-") for k in files) == hours + 1
        and sum(k.startswith("fx/decisions-") for k in files) == hours,
        "receipt inventory",
    )
    states, formations, branches, boundaries = Counter(), {}, defaultdict(list), set()
    for n in range(1, hours + 1):
        hour = document(files[f"fx/hour-{n:02}.json"])
        path = f"fx/decisions-{n:02}.jsonl"
        check(
            hour["hour"] == n
            and hour["at"] == window["start"] + n * HOUR <= cutoff
            and hour["roll"] == partial["roll"]
            and hour["window_sha256"] == hashes["fx/window.json"]
            and hour["decisions_sha256"] == hashes[path]
            and hour["tape_sha256"] == hashes[f"fx/tape-{n:02}.jsonl"],
            "hour integrity",
        )
        local = Counter()
        for number, row, _ in lines(files[path]):
            ref = f"{path}#{number}"
            if row["kind"] != "boundary":
                check(row["branch"] in BOOKS, "unsupported book")
                branches[row["branch"]].append((ref, row))
                continue
            key = (clock(row["close"]), row["pair"])
            check(
                key not in boundaries and key[1] in window["policy"]["pairs"] and key[0] <= hour["at"],
                "boundary identity",
            )
            boundaries.add(key)
            local[row["status"]] += 1
            if row["status"] == "DETECTED":
                form = row["formation"]
                parent = form["formation_id"]
                check(parent not in formations and key == (form["close_ms"], form["instrument"]), "parent identity")
                formations[parent] = dict(form, receipt=ref, trend=row["trend"])
        check(dict(local) == _states(hour), "boundary counts")
        states.update(local)
    check(
        integer(partial["parents"]) == integer(partial["assessed"]) == 0
        and set(_states(partial)) <= {"MISSING", "WARMUP"},
        "unverifiable tail decisions",
    )
    states.update(partial["states"])
    check(
        dict(states) == _states(cut["summary"])
        and states["DETECTED"] == len(formations)
        and states["NO_SIGNAL"] + len(formations) == integer(cut["summary"]["assessed"]),
        "decision counts",
    )
    return states, formations, branches


def india_view(files, hashes, window, cut, cutoff, anchor):
    count = cut["india"]["verified"]
    check(
        sum(k.startswith("india/hour-") for k in files) == count and cutoff < window["session"],
        "unsupported India session",
    )
    events = list(lines(files["india/events.jsonl"]))
    running, index, last = sha256(), 0, window["start"]
    venues = {v: Counter() for v in INDIA}
    for n in range(3, 4 + count):
        end = min(cutoff + 1, anchor + n * HOUR)
        before = index
        while index < len(events) and events[index][1]["at"] < end:
            _, event, raw = events[index]
            check(last < clock(event["received"]) <= clock(event["at"]), "India chronology")
            last = event["at"]
            for v, counts in venues.items():
                obs = event["venues"][v]
                check(
                    obs["active"] is False
                    and obs["matched"] == 10
                    and obs["scan"] == "IDLE"
                    and not any(
                        obs[k]
                        for k in (
                            "scored",
                            "fills",
                            "open",
                            "pending",
                            "due",
                            "unpriced",
                            "unsettled",
                            "reserved",
                            "diff",
                            "errors",
                        )
                    ),
                    "India discrepancy",
                )
                counts[obs["status"]] += 1
            index += 1
            running.update(raw)
        if n < count + 3:
            hour = document(files[f"india/hour-{n:02}.json"])
            check(
                hour["digest"] == running.hexdigest()
                and hour["window_sha"] == hashes["india/window.json"]
                and hour["end"] == end
                and hour["samples"] == index - before,
                "India receipt integrity",
            )
    check(
        index == len(events)
        and index - before == cut["india"]["partial_contacts"]
        and last == cutoff_ms(cut["india"]["end"]),
        "India tail",
    )
    result = {}
    for v, counts in venues.items():
        check(dict(counts) == cut["india"]["venues"][v]["status"], "India contact counts")
        result[v] = dict(
            probes=index,
            status=dict(counts),
            matched=10,
            currency="INR",
            active_scores=0,
            setups=None,
            funded_readiness=None,
            performance=None,
            balances={
                k: events[-1][1]["venues"][v][k]
                for k in ("open", "pending", "due", "unpriced", "unsettled", "reserved", "diff")
            },
        )
    return dict(
        venues=result,
        eligible_session=False,
        completed=count,
        partial_probes=index - before,
        last_probe_ms=last,
        allocation_paise=0,
        owner=None,
    )


def project(files, pin, supplements=()):
    supplements = tuple(supplements)
    root, hashes = fingerprint(files)
    check(root == pin, "untrusted capture")
    cut = document(files["review/cutoff.json"])
    window, india = (document(files[k + "/window.json"]) for k in ("fx", "india"))
    cutoff = cutoff_ms(cut["cancelled"])
    check(
        window["head"] == india["head"] == cut["head"]
        and window["start"] <= cutoff < window["end"]
        and tuple(window["policy"]["books"]) == BOOKS
        and window["policy"]["risk_per_order_cents"] == 109,
        "registration mismatch",
    )
    states, forms, branches = decisions(files, hashes, window, cut, cutoff)
    tail_hour = integer(cut["partial"]["hour"])
    tape = _fx_tape(files, window["start"], tail_hour)
    feed, samples = collection(tape, window, cut["partial"]["roll"], cutoff)
    check(
        all(feed[k] == integer(cut["summary"][k]) for k in ("polls", "expected", "gaps", "healthy", "contacts"))
        and feed["last_poll_ms"] == cutoff_ms(cut["fx_last"]) == cut["partial"]["at"],
        "collection mismatch",
    )
    tail_start = window["start"] + (tail_hour - 1) * HOUR
    partial_polls = sum(t >= tail_start for t in samples)
    check(
        tail_start <= cutoff < tail_start + HOUR and partial_polls == integer(cut["partial"]["polls"]), "partial polls"
    )
    tail = {b["name"]: b for b in cut["partial"]["branches"]}
    check(len(cut["partial"]["branches"]) == len(tail) and set(tail) == set(BOOKS), "partial book inventory")
    books, paths = {}, {}
    for name in BOOKS:
        view = ledger(
            name,
            branches[name],
            forms,
            cutoff,
            samples,
            window["policy"]["limits"],
            entry_cutoff=window["entry_cutoff"],
            rollover=cut["partial"]["roll"],
        )
        summary, final = cut["books"][name], tail[name]
        check(
            summary["results"] == view["reasons"]
            and summary["postings"] == view["actions"]
            and summary["net"] == view["net_cents"] == final["realized_total"]
            and sorted(final["attempts_used"]) == view["attempts_used"],
            "book mismatch",
        )
        # This format requires a terminal result for every formation.
        opening_cash = integer(window["policy"]["limits"]["capital_cents"])
        last = view["postings"][-1] if view["postings"] else {}
        check(
            integer(final["cash"]) == last.get("cash_cents", opening_cash) == opening_cash + view["net_cents"]
            and integer(final["pending"]) == last.get("pending", 0) == 0
            and integer(final["open"]) == last.get("opened", 0) == 0
            and integer(final["held_cents"]) == last.get("held_cents", 0) == 0
            and integer(final["unpriced"]) == 0,
            "terminal balances",
        )
        view["balances"] = dict(
            pending=final["pending"],
            open=final["open"],
            unpriced=final["unpriced"],
            held_cents=final["held_cents"],
            due=None,
            unsettled=None,
            owner=None,
            unexplained_cents=final["cash"] - window["policy"]["limits"]["capital_cents"] - view["net_cents"],
        )
        books[name] = view
        for t in view["trades"]:
            key = tuple(t[k] for k in ("parent", "entry_ms", "entry_price", "exit_ms", "exit_price", "reason"))
            paths[key] = t["reason"]
    native = document(files["review/native.json"])
    check(clock(native["fx"]["at"]) > cutoff, "native snapshot chronology")
    heartbeats = {m: clock(document(files[m + "/status.json"])["at"]) for m in ("fx", "india")}
    check(all(t <= cutoff for t in heartbeats.values()), "post-cutoff status")
    check(all(e["run"] == window["id"] and e["capture"] == pin for e in supplements), "foreign addendum")
    return dict(
        run=window["id"],
        version=cut["head"],
        cancelled=cut["cancelled"],
        fingerprint=root,
        inputs=hashes,
        fx=dict(
            completed=cut["completed_fx"]["verified"],
            partial_polls=partial_polls,
            partial_states=cut["partial"]["states"],
            last=cut["fx_last"],
            feed=feed,
            recorded_states=dict(states),
            formations=forms,
            books=books,
            distinct_paths=dict(Counter(paths.values())),
            permission_now=False,
        ),
        india=india_view(files, hashes, india, cut, cutoff, window["start"]),
        historical_families={"Original": None, "V3": None},
        heartbeat_ms=heartbeats,
        policy_sha256={
            k: digest(json.dumps(p, sort_keys=True, separators=(",", ":")).encode())
            for k, p in (("fx", window["policy"]), ("india_limits", india["limits"]))
        },
        later_native_snapshot=dict(
            at=native["fx"]["at"], audit=native["fx"]["audit"], india_books=native["india"]["books"]
        ),
        lifecycle=chronology(supplements, cutoff),
    )


def render(report):
    fx, india = report["fx"], report["india"]
    feed, states = fx["feed"], Counter(fx["recorded_states"])
    paths = fx["distinct_paths"]
    end = cutoff_ms(report["cancelled"])
    lifecycle = report["lifecycle"]
    late = lifecycle["addendum"]["evidence"]
    supplement = (
        f"Verified {len(lifecycle['verified'])} · unknown chronology {len(lifecycle['unknown'])} · "
        f"late {len(late)} · unresolved {lifecycle['addendum']['unresolved']}"
        if late or lifecycle["unknown"] or lifecycle["verified"]
        else "No supplementary evidence supplied."
    )
    rows = [
        "# Cancelled paper evaluation · HOLD",
        "",
        f"Run `{report['run']}` · source `{report['version']}`",
        f"Cancelled {report['cancelled']} · last FX poll {fx['last']}. All clock times below are IST.",
        "Admission stopped. Ownership, child shutdown and final settlement are unverified. No flat certification.",
        f"Capture SHA-256 `{report['fingerprint']}`",
        "",
        "## FX collection",
        "",
        f"{fx['completed']} completed reports and a partial tail of {fx['partial_polls']:,} polls.",
        f"{feed['expected']:,} slots = {feed['polls']:,} polls + {feed['gaps']:,} missed. "
        f"{feed['contacts']:,} provider contacts. {feed['healthy']:,} all-fresh polls overlap the states below.",
        "",
        "| Rollover or cutoff | Unavailable | Waiting for continuity | Historical feed ready |",
        "|---:|---:|---:|---:|",
        f"| {feed.get('rollover_or_cutoff', 0):,} | {feed.get('unavailable', 0):,} | "
        f"{feed.get('waiting', 0):,} | {feed.get('feed_ready', 0):,} |",
        "",
        f"Historical readiness uses the registered gap limit of {feed['legacy_gap_ms']:,} ms. "
        f"{feed['continuous_ready']:,} ready polls also had 60 seconds of fresh samples without a missing slot.",
        "",
        "Feed readiness alone cannot establish permission. Reservations show what happened. Pre-decision permission is unknown. "
        "Post-event balances are snapshots. Authentication is unknown.",
        f"Last status {stamp(report['heartbeat_ms']['fx'])}. Current readiness is unknown.",
        "",
        "| Pair | Last distinct tick | Last usable receipt | Bid | Ask |",
        "|---|---|---|---:|---:|",
    ]
    for pair, q in sorted(feed["last_usable"].items()):
        rows.append(f"| {pair} | {stamp(q['observed_ms'])} | {stamp(q['received_ms'])} | {q['bid']} | {q['ask']} |")
    rows += [
        "",
        "## Recorded decisions",
        "",
        f"{sum(states.values()):,} boundaries including {sum(fx['partial_states'].values())} summary-only "
        f"tail boundaries. {states['DETECTED'] + states['NO_SIGNAL']:,} assessed, "
        f"{states['DETECTED']} formations, {states['NO_SIGNAL']:,} no setup, "
        f"{states['MISSING']:,} missing and {states['WARMUP']} warmup.",
        "Untimed decisions have no verified cutoff total. Fill times are checked against receipt polls.",
        "",
        "| Book | Reserved | Cancelled | Opened | Closed | Gross USD ¢ | Fees ¢ | Net ¢ |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, book in fx["books"].items():
        a = book["actions"]
        rows.append(
            f"| {name} | {a.get('RESERVED', 0)} | {a.get('CANCELLED', 0)} | {a.get('OPEN', 0)} | "
            f"{a.get('CLOSED', 0)} | {book['gross_cents']} | {book['fees_cents']} | {book['net_cents']} |"
        )
    rows += [
        "",
        f"{sum(paths.values())} distinct paths · {paths.get('RECOVERY', 0)} recovery exits · "
        f"{paths.get('STOP', 0)} stop. Never sum alternative books. "
        "Prices use instrument points. Fills already include slippage.",
        "",
    ]
    for name, book in fx["books"].items():
        rows.extend(
            [
                f"### {name}",
                "",
                ", ".join(f"{k} {v}" for k, v in sorted(book["reasons"].items())),
                "",
                " · ".join(f"{k} {v if v is not None else 'unknown'}" for k, v in book["balances"].items()),
                "",
            ]
        )
        for t in book["trades"]:
            rows.append(
                f"- {t['pair']} {t['reason']} · {stamp(t['entry_ms'])} at {t['entry_price']} → "
                f"{stamp(t['exit_ms'])} at {t['exit_price']} · net {t['net_cents']}¢ · "
                f"overrun {t['overrun_cents']}¢ against 109¢ · `{t['receipt']}`"
            )
        rows.append("")
    rows.extend(
        [
            "## India diagnostics · INR",
            "",
            f"{india['completed']} completed reports and {india['partial_probes']} partial probes per venue. "
            f"Last status {stamp(report['heartbeat_ms']['india'])}. No eligible session.",
            "The control covers ten shared issuers. Off-session counts alone cannot verify issuer identities. "
            "No scans observed. Setups, funded readiness and performance remain unknown. New allocation ₹0.",
            "",
        ]
    )
    for venue, info in india["venues"].items():
        rows.append(
            f"- {venue} · {info['probes']} off-session probes · {info['matched']} matches per probe · "
            f"{info['active_scores']} active scores · " + ", ".join(f"{k} {v}" for k, v in info["balances"].items())
        )
    later = report["later_native_snapshot"]
    rows.extend(
        [
            "",
            "## Separate evidence",
            "",
            f"Native FX snapshot at {stamp(later['at'])}, {later['at'] - end:,} ms after cancellation. "
            "Historical Original and V3 accounts remain separate. Their current state is unknown.",
            "See the JSON record for policy hashes, ready intervals, receipt IDs, decisions and every posting.",
            "",
            "## Linked addendum",
            "",
            supplement,
            *[f"- Late receipt {e['id']} · {e['received_ms']}" for e in late],
            "",
        ]
    )
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("review", "fx", "india"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--pin", required=True, help="previously verified capture SHA-256")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--supplement", type=Path, help="separately verified JSON array linked to run and capture")
    args = parser.parse_args()
    try:
        extra = document(args.supplement.read_bytes()) if args.supplement else []
        check(type(extra) is list, "invalid supplement")
        report = project(capture(args.review, args.fx, args.india), args.pin, extra)
        print(json.dumps(report, sort_keys=True, indent=2) if args.json else render(report))
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, OverflowError):
        parser.error("capture incomplete, contradictory or unsupported. Report unavailable.")


if __name__ == "__main__":
    main()
