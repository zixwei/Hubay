"""Login identity C1-C8 pins (docs/login-identity-design.md).

C8 matrix names are kept verbatim; blocker pins (desktop
challenge, cross-tenant approve, link/exchange tenant, legacy
cross-provider, exact redirect, wiring/audit, non-object types)
sit alongside them, plus route-level TestClient checks.
"""
import base64
import hashlib
import json
import time
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in login_identity_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "login_identity_test_part1.py",
    "login_identity_test_part2.py",
    "login_identity_test_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
