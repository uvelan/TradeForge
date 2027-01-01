"""Check the two original surfaces plus each clean, local evidence factory.

Only schema generation. No request dispatch, application startup, or storage.
"""

import argparse
import json
import sys

from scripts.verify_independence import current, differences, digest, isolated_cli

PATHS = {
    "/v2/news/events",
    "/v2/news/events/{id}",
    "/v2/news/coverage",
    "/v2/research/cases/{id}/evidence",
}


def receipt(market):
    if market not in ("INDIA", "FX"):
        raise ValueError("Unknown market")
    if "tradeforge.api" in sys.modules or "research_backend.app.main" in sys.modules:
        raise RuntimeError("A clean process is required")
    with isolated_cli() as baseline:
        from research_backend.app.contracts_v2 import create_app

        app = create_app(market, "standalone", None, lambda: 0)
        spec = app.openapi()
        if "tradeforge.api" in sys.modules or "research_backend.app.main" in sys.modules:
            raise RuntimeError("Evidence reader imported a legacy startup module")
        if set(spec["paths"]) != PATHS:
            raise ValueError("Unexpected additive route set")
        for path, methods in spec["paths"].items():
            if set(methods) != {"get"}:
                raise ValueError("Unexpected write permission")
            op = methods["get"]
            params = {p["name"] for p in op["parameters"] if p["required"]}
            required = {"venue", "subject", "horizon", "cutoff_ms"}
            if "{id}" in path:
                required.add("id")
            if "cases" in path:
                required.update({"portfolio", "version", "review_version"})
            if params != required or set(op["responses"]) != {"200", "403", "404", "409", "422", "503"}:
                raise ValueError("Missing evidence guard")
            for status, result in op["responses"].items():
                name = "Problem" if status != "200" else ("Case" if "cases" in path else "Page")
                if result["content"]["application/json"]["schema"] != {"$ref": "#/components/schemas/" + name}:
                    raise ValueError("Unexpected response envelope")
        actual = current()
        if differences(baseline, actual) or len(actual["operations"]) != 524:
            raise ValueError("Incumbent contract drift")
        return {
            "market": market,
            "legacy": digest(actual),
            "new_paths": digest(spec["paths"]),
            "models": digest(spec["components"]),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=("INDIA", "FX"))
    print(json.dumps(receipt(parser.parse_args().market), sort_keys=True))
