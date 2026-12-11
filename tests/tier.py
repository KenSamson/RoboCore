"""Test tiers (owner's ask, 2026-12-11; docs/testing-guide.md "Tiers").

regression: the main paths and every bug found on air -- run before each
            small deploy (python tests/run_tests.py, the default).
full:       everything, incl. slow edge cases -- before a schema or
            federation change, a release, or when the owner asks
            (python tests/run_tests.py --full).

run_tests.py sets ROBOCORE_TESTS; a suite run by itself is full.

A whole suite that is full-only has the line   TIER = "full"   at the top.
A full-only section in a suite:

    import tier
    if tier.FULL:
        ...                          # must leave no state later sections need
    else:
        tier.skip("what it covers")  # counted by run_tests.py
"""
import os

FULL = os.environ.get("ROBOCORE_TESTS", "full").strip().lower() != "regression"


def skip(what: str) -> None:
    print(f"SKIP (full only) {what}")
