"""Snapshot trust boundary. No operational ledgers are used."""
from hashlib import sha256

import pytest

from research_backend.app.replay.contracts import DOCUMENTS, PROJECTIONS, SOURCES, snapshot


def test_snapshot_pins_and_inventory(tmp_path):
    payload = {name: name.encode() for name in (*DOCUMENTS, *PROJECTIONS, *SOURCES)}
    for name, value in payload.items():
        (tmp_path / name.replace("/", "_")).write_bytes(value)
    manifest, roles = (sha256(payload[name]).hexdigest() for name in DOCUMENTS)
    args = dict(manifest_digest=manifest, names_digest=roles)
    assert snapshot(tmp_path, **args) == payload
    extra = tmp_path / "untrusted"
    extra.write_bytes(b"extra")
    with pytest.raises(ValueError, match="inventory"):
        snapshot(tmp_path, **args)
    extra.unlink()
    with pytest.raises(ValueError, match="untrusted"):
        snapshot(tmp_path, manifest_digest=manifest, names_digest="0" * 64)
    (tmp_path / "manifest.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="untrusted"):
        snapshot(tmp_path, **args)


def test_hardlinked_file_is_not_a_sealed_copy(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"marker")
    directory = tmp_path / "copy"
    directory.mkdir()
    for name in (*DOCUMENTS, *PROJECTIONS, *SOURCES):
        (directory / name.replace("/", "_")).hardlink_to(source)
    with pytest.raises(ValueError, match="linked"):
        snapshot(directory, manifest_digest="x", names_digest="y")


@pytest.mark.parametrize(("message", "expected"), [
    ("untrusted manifest.json", "PIN_MISMATCH"),
    ("invalid clock", "INVALID_CHRONOLOGY"),
    ("direct parent mismatch", "INVALID_JOIN"),
    ("missing or malformed receipt", "MISSING_RECEIPT"),
    ("duplicate receipt key", "DUPLICATE_KEY"),
])
def test_quarantine_has_safe_codes(message, expected, monkeypatch, capsys):
    from scripts import v31_receipts as cli

    def invalid(*args, **kwargs):
        raise ValueError(message + " confidential-marker")

    monkeypatch.setattr(cli, "snapshot", invalid)
    monkeypatch.setattr("sys.argv", ["read", ".", "--manifest-digest", "x", "--names-digest", "y"])
    assert cli.main() == 2
    out = capsys.readouterr()
    assert out.out == "" and out.err.strip() == f"QUARANTINE: {expected}"


def test_legacy_coverage_cannot_prove_hypothetical_outcomes():
    from scripts.v31_receipts import limitations

    flags = limitations()
    assert flags["formation_coverage"] is flags["expected_active_boundaries"] is None
    assert "consumer_delivery" in flags["missing"]
    assert {"matched_time_selection", "chronological_counterfactual", "wait_only"} <= flags["blocked"].keys()
