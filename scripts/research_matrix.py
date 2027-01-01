"""Build-stage trace. A matching test file alone does not establish release or host acceptance."""

from pathlib import Path
from xml.etree import ElementTree

RISK = (
    "policy_bounds_v5 runtime_profiles_v5",
    "v5_investigation research_tools_v5",
    "india_bounds_v5",
    "india_bounds_v5",
    "india_bounds_v5 v5_india_intraday",
    "policy_bounds_v5 paper_quotes",
    "policy_bounds_v5 compatibility_v5",
    "policy_bounds_v5",
    "v5_india_ownership india_bounds_v5",
    "v5_india_ownership india_bounds_v5",
    "policy_bounds_v5 paper_runtime",
    "policy_bounds_v5 ai_comparison",
    "scope_authority_v5 storage_profiles",
    "paper_runtime market_release",
    "compatibility_control_v5 paper_runtime",
    "compatibility_conversion_v5 holdings",
    "market_release connected_risk",
    "occurrences_v5 research_owner_check",
    "scope_authority_v5 v5_rehearsal",
)
AGENT = (
    "v5_india_filings v5_india_investigation",
    "v5_india_filings",
    "v5_india_investigation",
    "v5_india_investigation v5_india_ownership",
    "v5_fx_investigation",
    "v5_fx_investigation ai_comparison",
    "v5_fx_read",
    "research_tools_v5",
    "v5_investigation",
    "v5_investigation v5_market_evidence",
    "v5_model_evaluation",
    "v5_investigation",
    "research_tools_v5 v5_rehearsal",
    "v5_arms v5_model_evaluation",
    "legacy_fixtures agent_model",
    "review_v2 v5_ownership_api",
    "v5_investigation",
    "compatibility_v5",
    "research_tools_v5 v5_india_tool_parity v5_fx_tool_parity",
    "v5_arms v5_matrix",
    "v5_market_evidence v5_matrix",
    "compatibility_v5",
)
NEWS = (
    "v5_india_identity",
    "v5_india_read v5_india_tool_parity",
    "v5_india_identity",
    "v5_india_identity v5_india_read",
    "v5_india_collect",
    "v5_india_collect v5_fx_collect",
    "v5_india_read v5_fx_read",
    "v5_india_read",
    "v5_india_read evidence_reader_v2",
    "v5_india_filings",
    "v5_india_investigation",
    "v5_india_ownership",
    "v5_fx_identity v5_fx_read",
    "v5_fx_collect v5_fx_read",
    "v5_fx_collect",
    "v5_fx_investigation",
    "v5_fx_evaluation",
    "v5_india_collect v5_fx_collect",
    "contracts_v2 v5_fx_identity",
    "v5_investigation",
    "v5_investigation",
    "v5_arms v5_india_arms v5_fx_evaluation",
    "runtime_profiles_v5 v5_fx_evidence",
    "occurrences_v5 v5_rehearsal",
)
SAFETY = (
    "storage_profiles scope_authority_v5",
    "evidence_reader_v2 storage_profiles",
    "v5_investigation v5_ownership_api",
    "scope_authority_v5 v5_rehearsal",
    "occurrences_v5",
    "v5_release",
)
EVIDENCE = (
    "v5_investigation evidence_reader_v2",
    "v5_india_identity v5_fx_identity",
    "v5_arms v5_fx_evaluation",
    "review_v2 v5_ownership_api",
    "v5_model_evaluation v5_fx_evaluation",
    "v5_arms v5_matrix",
    "v5_india_arms",
    "contracts_v2 v5_fx_identity",
)
RELEASE = ("v5_release", "legacy_fixtures compatibility_v5", "v5_rehearsal v5_release")
CASES = {
    prefix + str(i).zfill(width): tuple("test_" + file for file in files.split())
    for prefix, group, width in (
        ("R", RISK, 2),
        ("E", AGENT, 2),
        ("A", ("v5_market_evidence",) * 18, 2),
        ("N", NEWS, 2),
        ("SAFE", SAFETY, 1),
        ("EV", EVIDENCE, 1),
        ("C", RELEASE, 1),
    )
    for i, files in enumerate(group, 1)
}


def selection(root: Path):
    result = []
    for target in sorted({name for group in CASES.values() for name in group}):
        matches = [
            p for folder in ("tests", "research_backend/tests") if (p := root / folder / (target + ".py")).is_file()
        ]
        if len(matches) != 1:
            raise ValueError(target)
        result.append(str(matches[0].relative_to(root)))
    return result


def receipts(path: Path):
    executed = {}
    for test in ElementTree.parse(path).iter("testcase"):
        if any(test.find(name) is not None for name in ("failure", "error", "skipped")):
            raise ValueError("Incomplete test execution")
        file = next((bit for bit in test.attrib["classname"].split(".") if bit.startswith("test_")), None)
        if file:
            executed.setdefault(file, []).append(test.attrib["name"])
    results = {}
    for key, files in CASES.items():
        nodes = [
            file + "::" + name
            for file in files
            for name in executed.get(file, ())
            if not key.startswith("A") or key in name
        ]
        if not nodes or any(file not in executed for file in files):
            raise ValueError("Missing execution for " + key)
        results[key] = nodes
    return results
