"""Per-account proxy pool for Octopus (pure standard library).

Borrowed idea (reimplemented from scratch, no third-party code): give every
account its own independent HTTP/SOCKS5 (or Clash-type) proxy, parse Clash
subscriptions, rotate round-robin and fail over on health errors.

sing-box is NOT bundled: upstream sing-box is GPL-3.0-or-later with an added
naming/non-association term, while this repository is proprietary
(All Rights Reserved). Shipping the sing-box binary inside Octopus would
trigger GPL source obligations. This module therefore only *generates*
sing-box outbound JSON for a sing-box binary the user installs themselves,
and otherwise works with plain HTTP/SOCKS5 proxy URLs.

Secrets (passwords, UUIDs) never appear in repr()/str(); they are only
emitted by proxy_url() and to_singbox_outbound(), which the caller must
treat as secret material.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Optional
from urllib.parse import parse_qsl, unquote, urlsplit

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in proxy_pool_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "proxy_pool_part1.py",
    "proxy_pool_part2.py",
    "proxy_pool_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
