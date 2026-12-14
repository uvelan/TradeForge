"""Kite full cash packets. Keep transport switches visible in the capture."""

import asyncio
import json
import struct
from decimal import Decimal
from time import monotonic
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from . import providers as p
from .contracts import Instrument, check


def decode(frame, tokens, venue, receipt):
    if isinstance(frame, str):
        if json.loads(frame).get("type") == "error":
            raise ValueError("Provider error")
        return []
    if len(frame) == 1:
        return []
    count, = struct.unpack_from(">H", frame)
    cursor = 2
    result = []
    for _ in range(count):
        length, = struct.unpack_from(">H", frame, cursor)
        cursor += 2
        if cursor + length > len(frame) or length not in (8, 44, 184):
            raise ValueError("Unexpected cash packet")
        token, last = struct.unpack_from(">II", frame, cursor)
        if token not in tokens:
            raise ValueError("Unknown instrument")
        if length == 184:
            volume, = struct.unpack_from(">I", frame, cursor + 16)
            epoch, = struct.unpack_from(">I", frame, cursor + 60)
            bq, bid = struct.unpack_from(">II", frame, cursor + 64)
            aq, ask = struct.unpack_from(">II", frame, cursor + 124)
            name = Instrument(venue=venue, symbol=tokens[token])
            row = p.normalized(name, epoch * 1000, receipt, Decimal(bid)/100 if bq else None,
                               Decimal(ask)/100 if aq else None, Decimal(last)/100, volume)
            result.append(dict(row, buy_qty=bq, sell_qty=aq, mode="KITE_FULL"))
        cursor += length
    if cursor != len(frame):
        raise ValueError("Packet boundary mismatch")
    return result


async def kite(connection, spec, lookup):
    tokens = {entry[0]: s for s, entry in lookup.items()}
    check(len(tokens) == len(spec.symbols), "Nonunique exchange tokens", 409)
    url = "wss://ws.kite.trade/?" + urlencode({"api_key": p.env("KITE_API_KEY"),
                                              "access_token": p.env("KITE_ACCESS_TOKEN")})
    while True:
        try:
            async with connect(url, proxy=None, open_timeout=6, close_timeout=2, compression=None,
                               max_size=1048576, max_queue=16, ping_interval=15) as socket:
                await socket.send(json.dumps({"a": "subscribe", "v": list(tokens)}))
                await socket.send(json.dumps({"a": "mode", "v": ["full", list(tokens)]}))
                last = monotonic()
                while True:
                    frame = await asyncio.wait_for(socket.recv(), 12)
                    batch = decode(frame, tokens, spec.venue, p.now())
                    if batch:
                        last = monotonic()
                    elif monotonic() - last > 20:
                        raise TimeoutError
                    yield batch
        except (OSError, WebSocketException, TimeoutError, struct.error, ValueError):
            # A REST sample is never treated as a replacement for a lost packet.
            stamp = p.now()
            yield [dict(symbol=s, observed=stamp, received=stamp, quality="INTERRUPTED",
                        bid=None, ask=None, last=None, volume=None, mode="KITE_RECONNECT")
                   for s in spec.symbols]
            for _ in range(10):
                await asyncio.sleep(2)
                rows = await p.snapshot(connection, spec)
                yield [dict(q, mode="KITE_REST") for q in rows]
