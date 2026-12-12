"""Resolve the plotted OHLC values against the immutable archive pins supplied by a chart."""
from hashlib import sha256
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, FiniteFloat

from .indicator_coverage import closed_candle_receipt, same_archived_candle
from .indicator_engine import Partition
from .market import FRAME_MIN
from .replay_archive import MAX_FILES, MAX_ROWS, MAX_WINDOW
from .storage import iter_complete_partition, read_partition


class ChartBar(BaseModel):
    time: int
    open: FiniteFloat
    high: FiniteFloat
    low: FiniteFloat
    close: FiniteFloat


class ChartLane(BaseModel):
    role: Literal["primary", "comparison"]
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = Field(max_length=4)
    feed_id: str = Field(min_length=1, max_length=200)
    price_basis: str = Field(min_length=1, max_length=64)
    partitions: list[Partition] = Field(min_length=1, max_length=50)
    bars: list[ChartBar] = Field(min_length=1, max_length=2000)


class FrozenChartLane(ChartLane):
    """Only constructed from a checksum-verified native replay, never from an upload."""
    partitions: list[Partition] = Field(min_length=1, max_length=MAX_FILES)
    bars: list[ChartBar] = Field(min_length=1, max_length=MAX_WINDOW)


def selected_receipt(bar, timeframe, cutoff=None):
    """A plotted row must itself be final, even before applying a plan's earlier cutoff."""
    if timeframe not in FRAME_MIN or bar.get("closed", True) is not True:
        raise HTTPException(409, "Plotted archive candle is not closed or timeframe is unknown")
    try:
        receipt = closed_candle_receipt(bar, FRAME_MIN[timeframe] * 60)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if cutoff is not None and receipt > cutoff:
        raise HTTPException(409, "Plotted archive bar unavailable at cutoff")
    return receipt


def _chart_values(bar):
    """Project a pinned row exactly as ChartBar does when a snapshot is saved."""
    try:
        values = ChartBar.model_validate(bar, strict=True).model_dump()
    except ValueError as exc:
        raise HTTPException(409, "Invalid archived chart values") from exc
    if any(bar[key] != value for key, value in values.items()):
        raise HTTPException(409, "Archived chart values lose precision")
    return values


def record_selected(selected, bar):
    """Check complete archived rows, including receipt and finality, before OHLC projection."""
    prior = selected.setdefault(bar["time"], bar)
    if prior is not bar:
        # The retained row is projected below. Validate discarded duplicates too.
        _chart_values(bar)
        if not same_archived_candle(prior, bar):
            raise HTTPException(409, "Conflicting selected chart bars")


def verified_lanes(db, request, signal=None):
    primary = request.lanes[0]
    peer = request.lanes[1] if len(request.lanes)==2 else None
    if signal is not None and peer is None:
        raise HTTPException(422, "Linked SMT lane attestations require both instruments")
    if (request.source not in {"MT5_SAVED", "DUKASCOPY_SAVED"} or primary.role != "primary"
            or primary.symbol != request.symbol or (peer and (peer.role != "comparison" or peer.symbol == primary.symbol))
            or any(lane.timeframe != request.timeframe for lane in request.lanes)):
        raise HTTPException(422, "Snapshot lanes differ from chart context")
    result = []
    for lane in request.lanes:
        times = [bar.time for bar in lane.bars]
        wanted = set(times)
        ids = [part.id for part in lane.partitions]
        if times != sorted(wanted) or len(set(ids)) != len(ids):
            raise HTTPException(422, "Snapshot requires ordered unique bars and distinct pins")
        if signal is not None:
            origin = signal["provenance"][lane.role]
            pins = origin.get("partitions") or [origin]
            expected_pins = [(pin.get("id") or pin.get("dataset_id"), pin.get("sha256")) for pin in pins]
            if (origin.get("symbol") != lane.symbol or origin.get("feed_id") != lane.feed_id
                    or origin.get("price_basis") != lane.price_basis or origin.get("source") != request.source
                    or expected_pins != [(pin.id, pin.sha256) for pin in lane.partitions]):
                raise HTTPException(409, f"{lane.role} archive differs from linked signal")
        observed = {}
        latest_availability = None
        for part in lane.partitions:
            row = db.execute("SELECT * FROM datasets WHERE id=?", (part.id,)).fetchone()
            expected = dict(provider=request.source.removesuffix("_SAVED"), kind="candles", symbol=lane.symbol,
                            timeframe=lane.timeframe, feed_id=lane.feed_id, price_basis=lane.price_basis, sha256=part.sha256)
            if row is None or any(row[key] != value for key, value in expected.items()):
                raise HTTPException(409, f"{lane.role} archive pin conflicts with catalog: {part.id}")
            try:
                # Native sessions already bounded all contributing partitions at capture.
                # An early decision can fall entirely before the ordinary chart reader's tail.
                rows = (iter_complete_partition(dict(row), max_rows=MAX_ROWS)
                        if request.decision_replay else read_partition(dict(row)))
                for bar in rows:
                    t = bar["time"]
                    if t not in wanted:
                        continue
                    available = selected_receipt(bar, lane.timeframe, request.cutoff)
                    latest_availability = available if latest_availability is None else max(latest_availability, available)
                    record_selected(observed, bar)
            except (OSError, ValueError, RuntimeError) as exc:
                raise HTTPException(409, f"{lane.role} partition {part.id}: {exc}") from exc
        plotted = [bar.model_dump() for bar in lane.bars]
        archived = [_chart_values(observed[t]) for t in times if t in observed]
        if archived != plotted:
            raise HTTPException(409, f"{lane.role} plotted OHLC differs from pinned archive")
        result.append({**lane.model_dump(exclude={"bars"}), "bar_times":times, "last_bar":plotted[-1],
                       "ohlc_sha256":sha256(json.dumps(plotted,sort_keys=True,separators=(",",":")).encode()).hexdigest()})
        if signal is not None:
            result[-1]["latest_bar_available_at"] = latest_availability
    return result


def reconstruct_lane(db, lane, *, provider=None, cutoff=None):
    """Reconcile a frozen selection before applying any decision-time exclusions."""
    import pyarrow.parquet as pq
    from .storage import verified_partition_file
    from .replay_archive import MAX_BYTES
    pins = lane.get("partitions", [])
    wanted = lane.get("bar_times", [])
    if not pins or len(pins)>MAX_FILES or not wanted or wanted!=sorted(set(wanted)) or len(wanted)>MAX_WINDOW:
        raise HTTPException(409, "Original chart selection is invalid or exceeds its read budget")
    selected = {}
    wanted_set = set(wanted)
    encoded = decoded = parquet_bytes = rows = 0
    for pin in pins:
        row = db.execute("SELECT * FROM datasets WHERE id=?", (pin["id"],)).fetchone()
        if (row is None or row["kind"] != "candles" or row["sha256"] != pin["sha256"] or
                provider is not None and row["provider"] != provider or
                any(row[k] != lane.get(k) for k in ("symbol","timeframe","feed_id","price_basis"))):
            raise HTTPException(409, "Original chart partition unavailable or changed")
        rows += row["rows_count"]
        if rows>MAX_ROWS:
            raise HTTPException(409, "Original chart partitions exceed the row budget")
        try:
            with verified_partition_file(dict(row),max_bytes=MAX_BYTES-encoded) as file:
                encoded += file.seek(0,2)
                file.seek(0)
                parquet = pq.ParquetFile(file,thrift_string_size_limit=MAX_BYTES,thrift_container_size_limit=100_000)
                if parquet.metadata.num_rows != row["rows_count"]:
                    raise ValueError("Partition row count differs from its manifest")
                parquet_bytes += sum(parquet.metadata.row_group(i).total_byte_size for i in range(parquet.num_row_groups))
                if parquet_bytes>MAX_BYTES:
                    raise ValueError("Original chart exceeds the decoded byte budget")
                for batch in parquet.iter_batches(batch_size=1024):
                    decoded += batch.nbytes
                    if decoded>MAX_BYTES:
                        raise ValueError("Original chart exceeds the decoded byte budget")
                    for bar in batch.to_pylist():
                        if bar["time"] not in wanted_set:
                            continue
                        selected_receipt(bar, lane["timeframe"], cutoff)
                        record_selected(selected, bar)
        except (ValueError,OSError,RuntimeError) as exc:
            raise HTTPException(409, "Original chart partition cannot be reconstructed") from exc
    bars = [selected[t] for t in wanted if t in selected]
    values = [_chart_values(bar) for bar in bars]
    digest = sha256(json.dumps(values,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if set(selected)!=wanted_set or digest!=lane.get("ohlc_sha256"):
        raise HTTPException(409, "Original chart selection is incomplete or its OHLC digest differs")
    return bars
