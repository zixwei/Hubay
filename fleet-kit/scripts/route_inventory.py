#!/usr/bin/env python3
"""Regenerate or check the frozen route snapshot (main.py split PR1).

Usage (from fleet-kit/):
    python scripts/route_inventory.py --write   # rewrite snapshot
    python scripts/route_inventory.py --check   # exit 1 on drift

Split PRs that only move handlers between modules must NOT change
the snapshot. A PR that adds/removes a real route rewrites it in the
same PR so review sees the route-table diff.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

SNAPSHOT = os.path.join(os.path.dirname(__file__), "..", "tests",
                        "main_route_inventory.json")


def _current_keys():
    from app.main import app
    from app.route_inventory import route_keys
    return route_keys(app)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()

    keys = _current_keys()
    if args.write:
        with open(SNAPSHOT, "w", encoding="utf-8") as fh:
            json.dump(keys, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print(f"wrote {len(keys)} routes to {os.path.normpath(SNAPSHOT)}")
        return 0

    with open(SNAPSHOT, encoding="utf-8") as fh:
        frozen = json.load(fh)
    if keys == frozen:
        print(f"route snapshot OK: {len(keys)} routes")
        return 0
    added = sorted(set(keys) - set(frozen))
    removed = sorted(set(frozen) - set(keys))
    for key in added:
        print(f"  + {key}")
    for key in removed:
        print(f"  - {key}")
    print("route snapshot drift; if intended, rerun with --write")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
