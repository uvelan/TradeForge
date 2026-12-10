"""Resolve the original bar arrays on a persisted SMT revision without broker access."""
from hashlib import sha256
import json
from fastapi import HTTPException


def verified_capture(event):
    captures = event.get("capture")
    if not isinstance(captures, dict):
        raise HTTPException(409, "Original SMT capture unavailable")
    for side in ("primary", "comparison"):
        record = captures.get(side)
        bars = record.get("bars") if isinstance(record, dict) else None
        if not isinstance(bars, list) or not bars:
            raise HTTPException(409, f"Original {side} SMT capture unavailable")
        if sha256(json.dumps(bars, sort_keys=True).encode()).hexdigest() != record.get("sha256"):
            raise HTTPException(409, f"Recorded evidence checksum mismatch in {side} capture")
    return captures
