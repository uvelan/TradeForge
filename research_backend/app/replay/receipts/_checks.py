"""Strict decoders for caller-authenticated, in-memory paper receipts."""
import csv
import io
import json
import re
from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class InvalidReceipt(ValueError):
    """Only constant messages may cross the evidence boundary."""


def check(condition, message):
    if not condition:
        raise InvalidReceipt(message)


def integer(value):
    check(type(value) is int, "expected integer")
    return value


def clock(ms):
    check(0 <= integer(ms) <= 253402280399999, "invalid clock")
    return ms


def cutoff_ms(text):
    instant = datetime.fromisoformat(text)
    check(instant.tzinfo is not None, "missing cutoff offset")
    return clock((instant - EPOCH) // timedelta(milliseconds=1))


def stamp(ms):
    return (EPOCH + timedelta(milliseconds=ms)).astimezone(IST).time().isoformat(timespec="milliseconds")


def identifier(value):
    check(isinstance(value, str) and value and value == value.strip(), "missing identifier")
    return value


def index(pairs):
    result = {}
    for key, val in pairs:
        check(key not in result, "duplicate receipt key")
        result[key] = val
    return result


def _invalid_number(_):
    raise InvalidReceipt("non-finite value")


def document(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=index, parse_constant=_invalid_number)


def table(data, fields, numbers):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    headers = reader.fieldnames or []
    check(len(headers) == len(set(headers)) and set(fields + numbers) <= set(headers), "invalid receipt header")
    for row in reader:
        check(None not in row and None not in row.values(), "invalid receipt width")
        for key in numbers:
            check(re.fullmatch(r"-?[0-9]+", row[key]), "invalid receipt amount")
            row[key] = int(row[key])
        yield row
