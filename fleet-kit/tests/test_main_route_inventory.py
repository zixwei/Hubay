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

Collection runs in a fresh subprocess: several audit tests
re-include routers into the shared app object (test_audit_s3_*),
which would otherwise pollute the in-process route table with
duplicates depending on test order.

Run:  python -m pytest tests/test_main_route_inventory.py -q
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(__file__)
FLEET_KIT = os.path.normpath(os.path.join(HERE, ".."))
SNAPSHOT = os.path.join(HERE, "main_route_inventory.json")
MAIN_PY = os.path.join(FLEET_KIT, "app", "main.py")

# fd277d3 actuals 9192/261; csp-report move-only -> 9171/260;
# needs-you move-only -> 9167/259; admin move-only -> 9157/258;
# entitlement move-only -> 9139/257; search move-only -> 9117/256;
# identity move-only -> 9093/255; tenant-key move-only -> 9070/254;
# internal move-only -> 9045/253; import move-only -> 9011/252;
# connect-codes move-only -> 8901/250;
# approval-grants move-only -> 8882/248;
# agent-secrets move-only -> 8831/246;
# nexus move-only -> 8787/244; tenants move-only -> 8734/242;
# events move-only -> 8582/240;
# webhooks move-only -> 8382/238;
# github move-only -> 8315/234;
# billing move-only -> 8259/230;
# workflows move-only -> 8184/225;
# workflow-runs move-only -> 8126/217;
# files move-only -> 7876/210;
# memories move-only (rebased on files) -> 7687/195;
# skills move-only (rebased on main) -> 7513/186;
# approvals move-only -> 7231/178;
# fleet move-only (rebased on main) -> 6543/147;
# ops+audit move-only (rebased on main) -> 6377/139;
# deliveries move-only (rebased on main) -> 6106/130.
# secrets move-only -> 6290/138.
# agents move-only (rebased on main) -> 4982/97.
# auth move-only (rebased on main) -> 4710/85;
# oauth move-only (rebased on main) -> 4521/75;
# group-chats move-only (rebased on main) -> 3845/41;
# health+bootstrap/tasks/a2a move-only (merged PR) -> 1508/0.
# main facade+parts move-only (wuse) -> 404/0.
# Lower in split PRs; never raise.
MAIN_PY_LINE_CEILING = 404
MAIN_PY_ROUTE_CEILING = 0

_COLLECT = (
    "import json;"
    "from app.main import app;"
    "from app.route_inventory import collect_routes;"
    "print(json.dumps(collect_routes(app)))"
)


def _fresh_routes():
    out = subprocess.run(
        [sys.executable, "-c", _COLLECT], cwd=FLEET_KIT,
        capture_output=True, text=True, timeout=120, check=True)
    return [tuple(row) for row in json.loads(out.stdout)]


def _frozen():
    with open(SNAPSHOT, encoding="utf-8") as fh:
        return json.load(fh)


def test_route_table_matches_frozen_snapshot():
    current = sorted(f"{m} {p}" for m, p, _mod in _fresh_routes())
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
    keys = [f"{m} {p}" for m, p, _mod in _fresh_routes()]
    assert len(keys) == len(set(keys))


def test_main_py_only_shrinks():
    with open(MAIN_PY, encoding="utf-8") as fh:
        source = fh.read()
    lines = source.count("\n")
    decorators = len(re.findall(
        r"^@app\.(?:get|post|put|patch|delete|websocket|head|options)\(",
        source, re.M))
    main_routes = sum(1 for _m, _p, module in _fresh_routes()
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
