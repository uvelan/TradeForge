"""Frozen Midnight capability for saved schema-3 definitions."""
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from . import midnight_calendar as calendars
from .strategy_evidence import fingerprint


METHOD = "MIDNIGHT_FVG_V1"
FRAMES = {"trigger": "M3", "context": "M15", "bias": "H1"}
AUTHORITY = "HISTORICAL_SIMULATION"
RULES = json.loads(calendars.RULES_PATH.read_bytes())


def manifest_path():
    return Path(os.getenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(calendars.QUOTE_MANIFEST)))


@lru_cache(maxsize=4)
def parsed_manifest(raw):
    return json.loads(raw)


# SHA-256 registrations from the frozen historical receipt and generated qualification fixture.
# Self-reported manifest metadata never grants either designation.
MANIFEST_KINDS = {
    "77948be61a09441ec809f898a1035d82a72fa5ec37139874b72b3c720d522041": "historical",
    "ab8e3e661dc87d7543bd527bb3ba6b2be20f01e04240c6e2d9f6e41e6ac09569": "fixture",
}


def input_kind(pin):
    return MANIFEST_KINDS.get(pin.get("quote_manifest_sha256"), "unrecognized")


def source_inputs(mode, saved_pin=None):
    manifest = manifest_path().read_bytes()
    calendar = None
    directory = Path(os.getenv("TRADEFORGE_MIDNIGHT_CALENDARS", str(calendars.BUNDLED)))
    if saved_pin is not None:
        if not isinstance(saved_pin.get("id"), str):
            raise ValueError("Invalid saved input pin")
        digest = saved_pin.get("calendar_sha256")
        if (digest is None) != (mode == "absent"):
            raise ValueError("Calendar availability differs from the saved version")
        if digest is not None:
            calendar = calendars.pinned_calendar(directory, digest)
    elif mode == "archived":
        # A configured fixture directory may supply a single separately labelled calendar.
        path = directory / "ff-weekly.json"
        if not path.exists():
            files = sorted(directory.glob("*.json"))
            if len(files) != 1:
                raise ValueError("Archived calendar input unavailable")
            path = files[0]
        calendar = calendars.load_calendar(path)
    pin = calendars.inputs(calendars.sha(manifest), calendars.sha(calendars.RULES_PATH.read_bytes()), calendar)
    if saved_pin is not None and pin != saved_pin:
        raise ValueError("The full input pin differs from the saved version")
    return parsed_manifest(manifest), pin, calendar


class MidnightDefinition(BaseModel, extra="forbid"):
    schema_version: Literal[3]
    method: Literal["MIDNIGHT_FVG_V1"]
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    status: Literal["DRAFT", "READY_FOR_EVALUATION"]
    variant: Literal["strict", "baseline"] = "strict"
    calendar_mode: Literal["archived", "absent"] = "archived"
    availability_modes: list[Literal["HISTORICAL_SIMULATION"]] = Field(default_factory=lambda: [AUTHORITY], min_length=1, max_length=1)
    timeframes: dict[str, str] = Field(default_factory=lambda: dict(FRAMES))
    effective_configuration: dict | None = None
    input_pin: dict | None = None


def midnight_template():
    return dict(schema_version=3, method=METHOD, name="Midnight FVG",
                description="Frozen New York midnight fair value gap strategy.", status="READY_FOR_EVALUATION",
                variant="strict", calendar_mode="archived")


def invalid(path, message):
    return dict(valid=False, status="INVALID_STRATEGY_DEFINITION", unresolved=[], errors=[
        dict(path=path, condition_id=None, code="INVALID_MIDNIGHT_CAPABILITY", expected=message, actual=None)])


def validate_midnight(payload):
    try:
        definition = MidnightDefinition.model_validate(payload)
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        return invalid(".".join(map(str, first["loc"])), first["msg"])
    if not definition.name.strip():
        return invalid("name", "A nonblank strategy name")
    if definition.timeframes != FRAMES:
        return invalid("timeframes", "The frozen M3 trigger, M15 context and H1 bias")
    try:
        _, pin, _ = source_inputs(definition.calendar_mode, definition.input_pin)
    except (OSError, ValueError) as error:
        return invalid("input_pin", str(error))
    settings = {k: v for k, v in RULES.items() if k != "variants"}
    settings["variant_settings"] = RULES["variants"][definition.variant]
    for key, expected in (("effective_configuration", settings), ("input_pin", pin)):
        provided = getattr(definition, key)
        if provided is not None and fingerprint(provided) != fingerprint(expected):
            return invalid(key, "The immutable settings and input identity for this variant")
    normalized = definition.model_dump() | dict(effective_configuration=settings, input_pin=pin)
    semantic = {k: v for k, v in normalized.items() if k not in {"name", "description", "status"}}
    return dict(valid=True, status="VALID_STRATEGY_DEFINITION", unresolved=[], errors=[], definition=normalized,
                configuration_fingerprint=fingerprint(semantic),
                restrictions=dict(purpose=AUTHORITY, source_authority=AUTHORITY, recorded_operational=False,
                                  evaluation_available=True, requires_schema_revision=False))
