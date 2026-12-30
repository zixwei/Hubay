"""main.py split guardrails (PR1: inventory + freeze, no handler moves).

Baseline fd277d3 (2026-12-29 structure audit follow-up):
app/main.py is 9,192 lines holding 261 of the Hub's 369 routes.
The split proceeds one route prefix per PR into app/routers/; these
tests make each move provably behaviour-preserving at the route
table level and stop main.py growing back:

1. Frozen snapshot: the full (method, path) route table equals
   tests/main_route_inventory.json exactly. A pure move changes
   nothing; adding/removing a real route must rewrite the snapshot
   in the same PR (scripts/route_inventory.py --write) so review
   sees the route diff.
2. No duplicate (method, path) rows.
3. main.py ceilings only shrink: line count and @app route
   decorators may go down as prefixes move out, never up. Split PRs
   lower the ceilings to the new actuals in the same PR.

Run:  python -m pytest tests/test_main_route_inventory.py -q
"""
import json
import os
import re

from app.main import app
from app.route_inventory import collect_routes, route_keys

HERE = os.path.dirname(__file__)
SNAPSHOT = os.path.join(HERE, "main_route_inventory.json")
MAIN_PY = os.path.join(HERE, "..", "app", "main.py")

# fd277d3 actuals. Lower in split PRs; never raise.
MAIN_PY_LINE_CEILING = 9192
MAIN_PY_ROUTE_CEILING = 261


def _frozen():
    with open(SNAPSHOT, encoding="utf-8") as fh:
        return json.load(fh)


def test_route_table_matches_frozen_snapshot():
    current = route_keys(app)
    frozen = _frozen()
    added = sorted(set(current) - set(frozen))
    removed = sorted(set(frozen) - set(current))
    assert current == frozen, (
        "route table drift vs tests/main_route_inventory.json\n"
        + "".join(f"  + {key}\n" for key in added)
        + "".join(f"  - {key}\n" for key in removed)
        + "pure handler moves must not drift; intended route changes "
          "rerun: python scripts/route_inventory.py --write")


def test_no_duplicate_routes():
    keys = route_keys(app)
    assert len(keys) == len(set(keys))


def test_main_py_only_shrinks():
    with open(MAIN_PY, encoding="utf-8") as fh:
        source = fh.read()
    lines = source.count("\n")
    decorators = len(re.findall(
        r"^@app\.(?:get|post|put|patch|delete|websocket|head|options)\(",
        source, re.M))
    main_routes = sum(1 for _m, _p, module in collect_routes(app)
                      if module == "app.main")
    assert lines <= MAIN_PY_LINE_CEILING, (
        f"app/main.py grew to {lines} lines (ceiling "
        f"{MAIN_PY_LINE_CEILING}); new routes go in app/routers/, "
        "see docs/main-py-split-inventory.md")
    assert decorators <= MAIN_PY_ROUTE_CEILING, (
        f"app/main.py @app routes grew to {decorators} "
        f"(ceiling {MAIN_PY_ROUTE_CEILING})")
    assert main_routes <= MAIN_PY_ROUTE_CEILING, (
        f"routes served from app.main grew to {main_routes} "
        f"(ceiling {MAIN_PY_ROUTE_CEILING})")
