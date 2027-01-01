"""Secret vault (docs/secret-vault.md): encrypted storage, per-agent
grants, audit by name only.

All values here are fake test strings. The no-plaintext assertions scan
the raw database file bytes and the audit log for the fake value.
"""
import base64
import importlib.util
import json
import os
import sqlite3
import stat
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key_map


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in secret_vault_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "secret_vault_test_part1.py",
    "secret_vault_test_part2.py",
    "secret_vault_test_part3.py",
    "secret_vault_test_part4.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
