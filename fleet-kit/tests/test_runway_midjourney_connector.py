"""Runway/Midjourney connector templates: BYO account, no secrets.

Runway ships an official hosted MCP (OAuth, user's own credits) and a
developer API (user's own key). Midjourney has no public official API
and prohibits automation, so there is deliberately no Midjourney
template. These tests pin that boundary; they do not prove a real
public-beta user OAuth login, generation, or client load (UNKNOWN
until verified with a real account in Cursor / Claude Code).

Caliber (owner ruling A, 2026-12-18; wuse propagation comment
7850272299): blockers are only strong-form escapes, explicit
binding escapes, legal-baseline false-blocks and performance
regressions. Descriptive / conceptual ambiguity passes and is
recorded as a known limitation; enumeration wordlists, stem
inventories, segmentation and coinage predicates no longer
decide admission and were deleted rather than expanded.

What remains structural: the doc is a dated evaluation snapshot
whose non-empty lines must equal EXPECTED_DOC_LINES exactly
(any appended, reworded, deleted or reordered line fails and
must update the pin in the same reviewed PR), the official
URL/host sets are pinned, and the two Runway templates are
pinned in shape. The template scan is two layers only: strong
form (exact brand token in its unambiguous spellings, the
standalone mj token, known vendor credential shapes, encoded
payloads decoding to the exact token) and explicit binding
(binding field / identifier / host / path component naming the
brand). Descriptive fields (note / description / comment /
account_ref) are not binding fields.

Guard authority (split head, attempt54 stop-loss): this scan
guard is a defence-in-depth hint layer, not an authoritative
judgement. Residual families are recorded as strict-xfail
limitation pins at the end of this file; real credential
protection rests on the format-whitelist trunk (the templates
themselves carry no key), not on this guard catching every
spelling.
"""
from runway_midjourney_doc import (
    os,
    re,
    unicodedata,
    Path,
    urlparse,
    pytest,
    REPO,
    TEMPLATES,
    MCP_TEMPLATE,
    ENV_TEMPLATE,
    OFFICIAL_MCP_URL,
    OFFICIAL_DOC_URLS,
    OFFICIAL_DOC_HOSTS,
    EXACT_DOC_LINES,
    _normalize,
    _read_doc,
    _assert_no_false_claims,
    _strict_json,
)
from runway_midjourney_scan import (
    _guardrail_section,
    _hashlib,
    _random,
    _time,
    _RULE_IDS,
    _PREFIXES,
    _REGISTRY,
    _ENV_NAME_RE,
    _strong_ids,
    _second_layer,
    _LABEL_COMPONENTS,
    _WEAK_CANONICAL,
    _prose_ids,
    _url_ids,
    _args_ids,
    _env_value_ids,
    _parsed_string_ids,
    _comment_ids,
    _scan_template,
    _assert_template_ok,
    _scan_registry_dir,
    _doc_ids,
)

# --- Split parts (move-only, 2027-01-01) ---------------------------
# Second split of this file (first: runway_midjourney_doc/scan):
# the test bodies live in runway_connector_test_*.py part files
# beside this facade and are exec'd into this namespace in order,
# exactly like Dart part files (same pattern as
# test_agent_connect.py): shared imports, parametrize marks and
# every test nodeid under test_runway_midjourney_connector.py are
# unchanged. Part files carry no test_ prefix and no _test.py
# suffix, so pytest never collects them standalone; not importable
# alone.
_PART_FILES = (
    "runway_connector_test_templates.py",
    "runway_connector_test_matrix.py",
    "runway_connector_test_attempt47.py",
    "runway_connector_test_attempt48_49.py",
    "runway_connector_test_attempt50_51.py",
    "runway_connector_test_attempt52.py",
    "runway_connector_test_attempt53_54.py",
    "runway_connector_test_split_pins.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
