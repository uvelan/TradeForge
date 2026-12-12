"""Immutable Parquet partitions with separate SQLite metadata registration."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
import hashlib
import json
import struct
import lzma
import math
import re
from pathlib import Path
from .config import MARKET_DIR
from .db import transaction, utc_now


@contextmanager
def _partition_transaction(connection):
    if connection is None:
        with transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db
        return

    # Releasing the savepoint must leave final commit authority with the caller.
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    connection.execute("SAVEPOINT research_partition_write")
    try:
        yield connection
        connection.execute("RELEASE research_partition_write")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK TO research_partition_write")
            connection.execute("RELEASE research_partition_write")
        raise


def _candle_metadata(records):
    """Arrow infers names from row zero. Preserve its order and append only supplied fields."""
    fields = {}
    for row in records:
        if "closed" in row:
            if type(row["closed"]) is not bool:
                raise ValueError("Candle closed status must be boolean")
            fields["closed"] = True
        if "available_at" in row:
            receipt = row["available_at"]
            if receipt is not None and (type(receipt) is not int or not -(2**63) <= receipt < 2**63):
                raise ValueError("Candle available_at must be integer seconds or null")
            fields["available_at"] = None
    if not fields:
        return records
    for i, row in enumerate(records):
        if not fields.keys() <= row.keys():
            records[i] = row | {k:default for k,default in fields.items() if k not in row}
    return records


def write_partition(provider:str,feed_id:str,symbol:str,kind:str,timeframe:str|None,price_basis:str,records:list[dict], *, connection=None, row_group_size=None)->dict:
    if not records: raise ValueError('Empty market dataset cannot be committed')
    if provider not in ('MT5','DUKASCOPY') or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._#+-]{0,31}',symbol):
        raise ValueError('Unsupported provider or symbol')
    if kind not in ('candles','ticks','arrival_candles'):raise ValueError('Invalid kind')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',feed_id):raise ValueError('Invalid feed identifier')
    try:
        import pyarrow as pa
    except ImportError as exc:
        raise RuntimeError('pyarrow is required for Parquet import: pip install -r requirements.txt') from exc
    records=sorted(records,key=lambda r:r['time'])
    if timeframe and timeframe not in {"M1", "M3", "M5", "M15", "M30", "H1", "H4", "D1"}:
        raise ValueError("Invalid timeframe")
    from tradeforge.publication import encoded_partition
    if kind == "candles":
        records = _candle_metadata(records)
    with encoded_partition(pa.Table.from_pylist(records), row_group_size) as (spool, digest):
        return publish_encoded_partition(provider, feed_id, symbol, kind, timeframe, price_basis, records,
                                spool, digest, connection)


def publish_encoded_partition(provider, feed_id, symbol, kind, timeframe, price_basis, records, spool, digest, connection):
    from . import db as catalog_db
    from tradeforge.catalog import CatalogIntegrityError
    from tradeforge.publication import publish

    if connection is not None:
        owner_file = connection.execute("PRAGMA database_list").fetchone()[2]
        if not owner_file or Path(owner_file).resolve() != catalog_db.DATABASE.resolve():
            raise ValueError("Import transaction belongs to a different partition publication owner")
    identity = json.dumps([provider, feed_id, symbol, kind, timeframe, price_basis, digest, 1])
    new_id = hashlib.sha256(identity.encode()).hexdigest()
    dt=datetime.fromtimestamp(int(records[0]['time']),timezone.utc)
    folder=MARKET_DIR/provider.lower()/f'feed={feed_id}'/f'symbol={symbol}'/kind/f'year={dt.year:04d}'/f'month={dt.month:02d}'
    if timeframe:
        folder=folder/f'timeframe={timeframe}'
    path = folder/f'part-{new_id}.parquet'
    with _partition_transaction(connection) as db:
        existing = db.execute("""SELECT * FROM datasets
            WHERE provider=? AND feed_id=? AND symbol=? AND kind=? AND timeframe IS ?
            AND price_basis=? AND sha256=? ORDER BY created_at LIMIT 1""",
            (provider,feed_id,symbol,kind,timeframe,price_basis,digest)).fetchone()
        record = dict(existing) if existing else dict(
            id=new_id, provider=provider, feed_id=feed_id, symbol=symbol, kind=kind,
            timeframe=timeframe, price_basis=price_basis, rows_count=len(records),
            first_time=datetime.fromtimestamp(int(records[0]['time']),timezone.utc).isoformat(),
            last_time=datetime.fromtimestamp(int(records[-1]['time']),timezone.utc).isoformat(),
            relative_path=str(path.relative_to(MARKET_DIR)), sha256=digest, created_at=utc_now())
        try:
            record = publish(db, "research", MARKET_DIR, record, spool, registered=existing is not None)
        except CatalogIntegrityError as error:
            raise RuntimeError(f"UNTRUSTED: {error}") from error
        if existing is None:
            db.execute("""INSERT INTO datasets(id,provider,feed_id,symbol,kind,timeframe,price_basis,
                rows_count,first_time,last_time,relative_path,sha256,created_at)
                VALUES(:id,:provider,:feed_id,:symbol,:kind,:timeframe,:price_basis,:rows_count,
                :first_time,:last_time,:relative_path,:sha256,:created_at)""", record)
    return {'id':record["id"],'provider':provider,'symbol':symbol,'rows':len(records),
            'relative_path':record["relative_path"],'sha256':digest}


def read_partition(dataset:dict,max_rows:int=2000)->list[dict]:
    from .archive_provenance import require_market_partition

    require_market_partition(dataset["id"])
    path=(MARKET_DIR/dataset['relative_path']).resolve()
    if not path.is_relative_to(MARKET_DIR.resolve()):raise ValueError('Invalid stored dataset path')
    if not path.exists():raise FileNotFoundError('Dataset missing from disk')
    with path.open('rb') as file:
        if hashlib.file_digest(file, 'sha256').hexdigest() != dataset['sha256']:
            raise RuntimeError('Dataset checksum mismatch')
        file.seek(0)
        return read_partition_tail(file, max_rows)


def read_partition_tail(file, max_rows):
    import pyarrow.parquet as pq

    parquet = pq.ParquetFile(file)
    groups = []
    remaining = max_rows
    for index in reversed(range(parquet.num_row_groups)):
        if remaining <= 0:
            break
        groups.append(index)
        remaining -= parquet.metadata.row_group(index).num_rows
    table = parquet.read_row_groups(list(reversed(groups)))
    return table.slice(max(0, table.num_rows - max_rows)).to_pylist()


@contextmanager
def verified_partition_file(dataset, *, max_bytes=None):
    from tempfile import TemporaryFile
    from tradeforge.catalog import CatalogIntegrityError, verify_artifact
    from .archive_provenance import require_market_partition

    require_market_partition(dataset["id"])
    path = (MARKET_DIR / dataset["relative_path"]).resolve()
    if not path.is_relative_to(MARKET_DIR.resolve()):
        raise ValueError("Invalid stored dataset path")
    with TemporaryFile() as file:
        try:
            verify_artifact(path, dataset["sha256"], file, **({"max_bytes": max_bytes} if max_bytes is not None else {}))
        except CatalogIntegrityError as exc:
            raise RuntimeError(str(exc)) from exc
        file.seek(0)
        yield file


def iter_complete_partition(dataset, *, max_rows, batch_size=8192, columns=None):
    """Verify and read every row in bounded batches, without the chart tail limit."""
    import pyarrow.parquet as pq

    expected = dataset["rows_count"]
    if not 0 < expected <= max_rows or not 0 < batch_size <= 8192:
        raise ValueError("Partition exceeds the complete-read budget")
    with verified_partition_file(dataset) as file:
        parquet = pq.ParquetFile(file)
        if parquet.metadata.num_rows != expected:
            raise ValueError("Partition row count differs from its manifest")
        count = 0
        for batch in parquet.iter_batches(batch_size=batch_size, columns=columns):
            count += batch.num_rows
            if count > expected:
                raise ValueError("Partition row count differs from its manifest")
            yield from batch.to_pylist()
        if count != expected:
            raise ValueError("Incomplete partition read")


POINT_SCALES = {"EURUSD":100000, "GBPUSD":100000, "USDJPY":1000, "XAUUSD":1000}


def decode_bi5(payload:bytes, symbol:str,day:datetime,hour:int|None=None)->list[dict]:
    """Dukascopy big-endian .bi5 daily (current documented) or hourly (legacy).
    Recognizes symbol point-scale for supported instruments only. Bid/ask preserved.
    """
    if symbol not in POINT_SCALES:
        raise ValueError('Unsupported instrument; point scaling must be explicitly defined')
    if len(payload)>40_000_000:raise ValueError('Compressed file exceeds 40MB safety limit')
    maximum = 10_000_000
    try:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_AUTO, memlimit=64 * 1024 * 1024)
        raw = decoder.decompress(payload, max_length=maximum + 1)
    except lzma.LZMAError as error:
        raise ValueError('Invalid or unsupported BI5 compression') from error
    if len(raw) > maximum:
        raise ValueError('Decompressed BI5 exceeds the 500,000-tick import limit')
    if not decoder.eof or decoder.unused_data:
        raise ValueError('Truncated BI5 stream or unexpected trailing data')
    if len(raw)%20:raise ValueError('Invalid bi5 record size')
    if day.utcoffset() != timedelta(0) or hour is not None and not 0 <= hour < 24:
        raise ValueError("Use a UTC day and a valid optional hour")
    multiplier = POINT_SCALES[symbol]
    base = int(day.replace(hour=hour or 0,minute=0,second=0,microsecond=0).timestamp())
    records=[]
    max_ms=3600_000 if hour is not None else 86_400_000
    for index,(ms,ask,bid,ask_vol,bid_vol) in enumerate(struct.iter_unpack('>IIIff',raw)):
        if ms>=max_ms:raise ValueError('Record outside declared day/hour')
        if not (0<bid<=ask):raise ValueError('Invalid market bid/ask')
        if not all(math.isfinite(volume) and volume >= 0 for volume in (ask_vol, bid_vol)):
            raise ValueError('Invalid market volume')
        records.append({'time':base+ms//1000,'time_ms':base*1000+ms,
            'bid_units':int(bid),'ask_units':int(ask), 'scale':multiplier,'source_order':index,
            'ask_volume':float(ask_vol),'bid_volume':float(bid_vol)})
    return records


def canonical_ticks(records, *, scale=None):
    """Use one source scope. Its ordinal breaks ties at identical milliseconds."""
    ordered = sorted(records, key=lambda tick: (tick["time_ms"], tick["source_order"]))
    previous = None
    for tick in ordered:
        ms, sequence, units = tick["time_ms"], tick["source_order"], tick["scale"]
        if (type(ms) is not int or ms < 0 or tick["time"] != ms // 1000
                or type(sequence) is not int or sequence < 0):
            raise ValueError("Invalid tick timestamp or source order")
        if scale is None:
            scale = units
        if (type(units) is not int or units <= 0 or units != scale
                or not 0 < tick["bid_units"] <= tick["ask_units"]):
            raise ValueError("Invalid bid/ask or inconsistent point scale")
        if previous and (ms, sequence) == (previous["time_ms"], previous["source_order"]):
            if tick != previous:
                raise ValueError("Conflicting tick quotes for the same source identity")
            continue
        previous = tick
        yield tick


def aggregate_ticks(records, timeframe_min):
    if timeframe_min not in (1, 5):
        raise ValueError("Use M1 or M5 tick aggregation")
    return fold_ticks(canonical_ticks(records), timeframe_min)


def fold_ticks(ordered, timeframe_min):
    """Fold an already verified and canonically ordered tick stream."""
    step = timeframe_min * 60
    result = []
    bar = None
    for tick in ordered:
        slot = tick["time"] // step * step
        bid = tick["bid_units"] / tick["scale"]
        ask = tick["ask_units"] / tick["scale"]
        if bar is None or bar["time"] != slot:
            bar = {"time":slot,"open":bid,"high":bid,"low":bid,"close":bid,
                   "ask_open":ask,"ask_high":ask,"ask_low":ask,"ask_close":ask,"volume":1}
            result.append(bar)
        else:
            bar["high"] = max(bar["high"], bid)
            bar["low"] = min(bar["low"], bid)
            bar["close"] = bid
            bar["ask_high"] = max(bar["ask_high"], ask)
            bar["ask_low"] = min(bar["ask_low"], ask)
            bar["ask_close"] = ask
            bar["volume"] += 1
    return result
