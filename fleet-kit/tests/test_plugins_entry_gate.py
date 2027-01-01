"""#322 attempt44 entry-gate completion (design v1 + v2.3).

Row mapping (A12/L15: per-row, no aggregate-only PASS):
- test_missing01..50 map 1:1 to the 50 self-reported missing
  rows of the attempt44 entry table (7886198095), in order.
  Row 27 limitation pin, row 44 constructive, row 48 smoke,
  row 50 documentation.
- test_wuse_a01..a15 map 1:1 to wuse audit A1-A15
  (7886474417): A1 install-400 no-echo, A2 percent label,
  A3 uppercase/camel label, A4 deletion closure, A5 perf
  adversarial, A6 fixed-point matrix, A7 holdout disjoint,
  A8 args independent strong, A9 sessionx near-miss,
  A10 query code, A11 your three forms, A12 per-row mapping,
  A13 _view version, A14 auth api_key/none, A15 strong all
  fields.
- test_wuse_b01..b03 map to B1-B3 detail (B-PH glued set,
  B-WARN strong names, B-ARGS hooks forms). B04-B34 remainder
  (PASS rows narrowed to the tested subset; remainder rows
  below, each with its covering function):
  Gate2 re-walk (7887226185) B remainder mapping, per item:
  B04 -> test_m18_stored_strings_three_way
  B05 -> test_wuse_b02_warnings_strong_names_all_forms
  B06 -> test_m09_source_boundaries
  B07 -> test_m19_closed_set_union_2098
  B08 -> test_wuse_l04_window_token_branches_pct_rounds
  B09 -> test_wuse_l05_numeric_each_case
  B10 -> test_wuse_l06_bool_k2_order_k3_m1
  B11 -> test_m05_three_token_window_discriminating
  B12 -> test_wuse_b01_placeholder_glued_contexts_separators
  B13 -> test_wuse_b03_hooks_forms_beyond_redacted
  B14 -> test_wuse_l08_url_per_field_port_pass_side
  B15 -> test_wuse_l09_caps_each_field
  B16 -> test_wuse_l09_caps_each_field
  B17 -> test_wuse_l09_caps_each_field
  B18 -> test_wuse_l09_caps_each_field
  B19 -> test_wuse_a14_auth_enum_api_key_none
  B20 -> test_m20_param_name_illegal
  B21 -> test_missing30_default_prompt_caps
  B22 -> test_wuse_l09_caps_each_field
  B23 -> test_m21_env_50_passes
  B24 -> test_wuse_l13_decode_rounds_linear_baseline_path
  B25 -> test_missing32_args_caps_and_control_chars
  B26 -> test_wuse_l02_env_hooks_camel_query_prose_fields
  B27 -> test_m22_segment_and_asset_paths
  B28 -> test_m23_strong_validation_negatives
  B29 -> test_m24_near_synonym_limitation
  B30 -> test_m25_b2_family_three_positions
  B31 -> test_m26_b4_family_three_positions
  B32 -> test_m27_qualifier_compound_tiers
  B33 -> test_wuse_a06_fixed_point_matrix_cases
  B34 -> test_wuse_a05_performance_adversarial_cases
  The boundary table below is not B remainder evidence.
- test_wuse_l01..l15 map 1:1 to漏行 L1-L15 families.
- G1-G5 (M-GATE4 explanation, also docs/plugins.md):
  G1 five steps raw(format+strip+warnings at raw layer,
  raw string never persisted) -> per-field format ->
  whitelist normalization -> structural rescan -> sha over
  normalized only; _view re-checks stored columns/manifest
  and is not a sixth write step.
  G2 B-PH: _PLACEHOLDER_TOKEN is extraction-layer whole-form
  capture; _is_placeholder is the value grammar judge and
  strong-form inner content is judged before any placeholder
  exemption (P1), open/close alternatives are bound (P2);
  both raw layer and rescan judge bindings, glued forms
  fall back to generic capture in both.
  G3 B-ARGS: user/pass/header are special-judged flags,
  args and hooks share _scan_args (hooks via shlex), bare
  assignment element pairs with the next element unless it
  is a flag, pairing names go through fold+percent-decode
  (P3/P10), header-name elements judge strong-form (P14).
  G4 B-WARN: warnings never persist and never enter sha;
  strong-form names count-only before ordinary echo.
  B-CMD: command rescan keeps identifier strong-form
  residual check after the UNC format gate.
  G5 diff scope (gate2 head): plugins.py extraction/binding/
  args/header/url-port/lifecycle strictness, router raw-body
  entry, entry-gate + gate2 tests, docs; no new word table,
  closed set stays 2098.
- C corrections: query untested list completed in L3
  (code/signature/sess/sessid/pass/awsaccesskeyid added);
  K2 stems stateless/cookie already covered
  (test_missing17_19 + L6); bracket <token> already covered
  (test_missing20_23 + A11).
Rejection sources: (i) format, (ii) exact-label,
(iii) strong-form; every refusal carries [source=...] and
never echoes the rejected value or key.
"""
import ast
import base64
import codecs
import copy
import json
import os
import pathlib
import re
import statistics
import time

import pytest
from fastapi.testclient import TestClient

from app import config, registry
from app import storage as db
from app.identity.keyhash import hash_key_map
from app.main import app
from app.plugins import (PluginError, _numeric_reject, _pct_decode,
                         _view, _word_like, install, list_plugins,
                         set_enabled, uninstall, update_check,
                         validate_manifest)

BASE = {"name": "demo-plugin", "version": "1.0.0",
        "description": "Demo", "author": {"name": "zixwei"},
        "skills": ["skills/demo"],
        "mcpServers": {"demo-remote": {"url": "https://example.test/mcp"}},
        "connectors": [{"id": "slack", "auth": "oauth"}],
        "interface": {"displayName": "Demo", "category": "tools"}}
STRONG = "sk-" + "a" * 39


def ok(mut=None, manifest=None):
    m = copy.deepcopy(BASE if manifest is None else manifest)
    if mut:
        mut(m)
    return validate_manifest(m)


def bad(mut=None, manifest=None, source=None):
    m = copy.deepcopy(BASE if manifest is None else manifest)
    if mut:
        mut(m)
    with pytest.raises(PluginError) as caught:
        validate_manifest(m)
    assert caught.value.status == 400
    if source is not None:
        assert caught.value.source == source, caught.value.message
        assert f"[source={source}]" in caught.value.message
    return caught.value


def field(key, value):
    return lambda m: m.update({key: value})


@pytest.fixture()
def env(tmp_path, monkeypatch):
    config.DATABASE_PATH = str(tmp_path / "fleet.db")
    db.init_db()
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a"})))
    registry.register_agent("tenant-a", "agent-a", "A", "http://a", [])
    registry.approve_agent("tenant-a", "agent-a")



# --- Split parts (move-only, 2026-12-31) ---------------------------
# The test bodies live in plugins_entry_gate_*.py part files beside
# this facade and are exec'd into this namespace in order, exactly
# like Dart part files (same pattern as test_quota_sync.py /
# fleet-kit/scripts/agent_connect.py): shared helpers (ok/bad/field),
# the env fixture and every test nodeid under
# test_plugins_entry_gate.py are unchanged. Part files carry no
# test_ prefix, so pytest never collects them standalone; they are
# not importable alone.
_PART_FILES = (
    "plugins_entry_gate_rows1_19.py",
    "plugins_entry_gate_rows20_38.py",
    "plugins_entry_gate_rows39_50_extra.py",
    "plugins_entry_gate_boundary_limitations.py",
    "plugins_entry_gate_wuse_a.py",
    "plugins_entry_gate_wuse_b_l09.py",
    "plugins_entry_gate_wuse_l10_c.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
