"""Hub-side third-party OAuth (P3 #b3lnso, design v2.3-v2.8).

Confidential client lives only on the Hub: provider client_secret is
read from Hub env, never shipped to clients, never logged. State is
256-bit, hash-only at rest, 10-minute, one-time atomic consume,
bound to tenant + session hash + provider + redirect_uri + PKCE
verifier hash. Tokens are envelope-encrypted AES-256-GCM with
AAD=tenant|provider|account and an integer key version; key
material lives only in Hub env (never in DB, backup, or logs).
Unknown key version means reauthorization, never plaintext
downgrade and never trying another version.

Refresh is single-flight per tenant+provider+account via a journal
row written before the provider call, token-version CAS writeback,
and a recoverable `lost` state on transport failure: the old
refresh token is never replayed after a lost response, and a newer
stored version is never overwritten.

Secret switch (B-C7): 72h dual-read window recorded hash-only
in oauth_secret_switch, audited; old secret dead outside it.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import storage as db
from app.outbound import check_outbound_url, open_no_redirect


# --- Split parts (move-only, 2027-01-01) ---------------------------
# The implementation lives in oauth_hub_*.py part files beside
# this facade and is exec'd into this namespace in order, exactly
# like Dart part files (same pattern as secret_vault.py): shared
# globals (transport), private-name access and monkeypatching of
# oauth_hub.* are all unchanged, and the import surface
# `from app import oauth_hub` is unchanged. Packaging:
# build_hub_payload.ps1 copies fleet-kit/app recursively and keeps
# .py files, so the parts ship beside the facade. Part files are
# not importable alone.
_PART_FILES = (
    "oauth_hub_core.py",
    "oauth_hub_keys.py",
    "oauth_hub_provider.py",
    "oauth_hub_flow.py",
    "oauth_hub_tokens.py",
    "oauth_hub_disconnect.py",
    "oauth_hub_refresh.py",
    "oauth_hub_switch.py",
    "oauth_hub_audit.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
