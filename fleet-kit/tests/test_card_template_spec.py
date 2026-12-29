"""Card template spec contract: docs/card-template.schema.json is
pinned to both shipped validators so the spec cannot drift from the
code silently.

- the schema example validates under
  review_flow.validate_commander_card (commander entry point);
- every schema-required field is really required there, and the one
  optional field (lease_minutes) really defaults;
- unknown fields are refused at every level the schema closes;
- the four creation fields land on a fleet board card unchanged
  (board entry point, Board.add_task);
- docs/card-template-spec.md exists and names both entry points.

Run:  python -m pytest tests/test_card_template_spec.py -q
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app import review_flow as rf
from octopus.fleet import Board, FleetError

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
with open(os.path.join(ROOT, "docs", "card-template.schema.json"),
          encoding="utf-8") as fh:
    SCHEMA = json.load(fh)
EXAMPLE = SCHEMA["examples"][0]


def test_schema_example_validates_and_round_trips():
    out = rf.validate_commander_card(copy.deepcopy(EXAMPLE))
    assert out["instruction"] == EXAMPLE["instruction"]
    assert out["deliverables"] == EXAMPLE["deliverables"]
    assert out["acceptance_criteria"] == EXAMPLE["acceptance_criteria"]
    assert out["non_goals"] == EXAMPLE["non_goals"]
    assert out["change_record"] == EXAMPLE["change_record"]
    assert out["conclusion_binding"] == EXAMPLE["conclusion_binding"]
    assert out["lease_minutes"] == EXAMPLE["lease_minutes"]


def test_schema_required_fields_are_really_required():
    for field in SCHEMA["required"]:
        card = copy.deepcopy(EXAMPLE)
        del card[field]
        with pytest.raises(ValueError):
            rf.validate_commander_card(card)
    # lease_minutes is the only optional property, and it defaults.
    optional = set(SCHEMA["properties"]) - set(SCHEMA["required"])
    assert optional == {"lease_minutes"}
    card = copy.deepcopy(EXAMPLE)
    del card["lease_minutes"]
    assert rf.validate_commander_card(card)["lease_minutes"] == \
        SCHEMA["properties"]["lease_minutes"]["default"]


def test_schema_closed_levels_refuse_unknown_fields():
    def closed_paths(node, path=()):
        if isinstance(node, dict):
            if node.get("additionalProperties") is False:
                yield path
            for key, sub in node.get("properties", {}).items():
                yield from closed_paths(sub, path + (key,))
            if isinstance(node.get("items"), dict):
                yield from closed_paths(node["items"], path + ("[]",))

    paths = list(closed_paths(SCHEMA))
    assert paths, "schema must close at least the card level"
    for path in paths:
        card = copy.deepcopy(EXAMPLE)
        node = card
        for step in path:
            node = node[0] if step == "[]" else node[step]
        node["__unknown__"] = 1
        with pytest.raises(ValueError):
            rf.validate_commander_card(card)


def test_creation_fields_land_on_board_card_unchanged():
    board = Board()
    task = board.add_task(
        "T-spec-1", "card template spec", dispatcher="muse",
        reviewer="wuse", assignee="zuse",
        instruction=copy.deepcopy(EXAMPLE["instruction"]),
        deliverables=list(EXAMPLE["deliverables"]),
        acceptance_criteria=copy.deepcopy(EXAMPLE["acceptance_criteria"]),
        non_goals=copy.deepcopy(EXAMPLE["non_goals"]))
    assert task.instruction.text == EXAMPLE["instruction"]["text"]
    assert task.instruction.kind == EXAMPLE["instruction"]["kind"]
    assert task.instruction.source == EXAMPLE["instruction"]["source"]
    assert task.deliverables == EXAMPLE["deliverables"]
    assert task.acceptance_criteria == EXAMPLE["acceptance_criteria"]
    assert task.non_goals == EXAMPLE["non_goals"]
    # Board all-or-none: dropping one creation field is refused.
    with pytest.raises(FleetError):
        board.add_task(
            "T-spec-2", "partial", dispatcher="muse", reviewer="wuse",
            instruction=copy.deepcopy(EXAMPLE["instruction"]),
            deliverables=list(EXAMPLE["deliverables"]))


def test_spec_doc_names_both_entry_points():
    with open(os.path.join(ROOT, "docs", "card-template-spec.md"),
              encoding="utf-8") as fh:
        spec = fh.read()
    for token in ("POST /fleet/tasks", "validate_commander_card",
                  "_validate_six_field", "card-template.schema.json",
                  "change_record", "conclusion_binding", "lease_minutes"):
        assert token in spec, token


# --- relay-source + blank-glyph parity (narrow fix) -----------------------
# The two validators must agree: a relay source that impersonates the
# owner is refused at BOTH entry points, and blank-glyph-only text is
# blank at BOTH entry points (previously: board stored variant relay
# sources verbatim, commander accepted blank-glyph-only fields that the
# board then refused at landing).

RELAY_SOURCE_SPOOFS = [
    "User", "USER", "Owner", "OWNER", " user ", "\tuser\n",
    "\uff55ser",          # fullwidth u
    "us\u200ber",         # zero-width space inside
    "us\ufeffer",         # BOM inside
    "u.s.e.r", "us er", "ow ner", "u_s_e_r", "u-s-e-r", "o:w:n:e:r",
    "%75ser", "&#117;ser", "&#x75;ser", "\\u0075ser",
    "dXNlcg==",           # base64 user
    "us\u0435r",          # Cyrillic e
    "\u03bfwner",         # Greek omicron
    "us\xa0er",           # NBSP inside
]

BLANK_GLYPH_ONLY = [
    "\u2800\u3164\uffa0\u115f\u1160",  # blank glyphs
    "\u200b\ufeff",                    # zero-width / BOM
    "\u0301\u0302",                    # standalone combining marks
    "\ue000\uf8ff",                    # private use
    "\ufffd\ufffc",                    # replacement / object replacement
    "   ", "",
]


def _board_card(source, kind="relay"):
    board = Board()
    return board.add_task(
        "T-parity", "parity", dispatcher="muse", reviewer="wuse",
        assignee="zuse",
        instruction={"text": "do it", "kind": kind, "source": source},
        deliverables=["d"],
        acceptance_criteria=[{"text": "a", "check": "c"}],
        non_goals=[{"text": "n", "judge": "j"}])


@pytest.mark.parametrize("source", RELAY_SOURCE_SPOOFS)
def test_board_refuses_relay_source_spoofs(source):
    with pytest.raises(FleetError):
        _board_card(source)


@pytest.mark.parametrize("source", RELAY_SOURCE_SPOOFS)
def test_commander_refuses_relay_source_spoofs(source):
    card = copy.deepcopy(EXAMPLE)
    card["instruction"]["source"] = source
    with pytest.raises(ValueError):
        rf.validate_commander_card(card)


@pytest.mark.parametrize(
    "source", ["muse", "zuse", "antigravity", "g3", "my-agent_1",
               "agent:user", "user-1"])
def test_board_accepts_canonical_relay_source(source):
    assert _board_card(source).instruction.source == source


@pytest.mark.parametrize("source", ["user", "owner"])
def test_board_accepts_original_owner_source(source):
    task = _board_card(source, kind="original")
    assert task.instruction.source == source


def _set_path(card, path, value):
    node = card
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = value


COMMANDER_TEXT_PATHS = [
    ("instruction", "text"),
    ("deliverables", 0),
    ("acceptance_criteria", 0, "text"),
    ("acceptance_criteria", 0, "check"),
    ("non_goals", 0, "text"),
    ("non_goals", 0, "judge"),
    ("change_record", "change"),
    ("change_record", "impact"),
    ("conclusion_binding", "head"),
    ("conclusion_binding", "invalidation"),
]


@pytest.mark.parametrize("path", COMMANDER_TEXT_PATHS)
@pytest.mark.parametrize("blank", BLANK_GLYPH_ONLY)
def test_commander_refuses_blank_glyph_only_fields(path, blank):
    card = copy.deepcopy(EXAMPLE)
    _set_path(card, path, blank)
    with pytest.raises(ValueError):
        rf.validate_commander_card(card)


@pytest.mark.parametrize("blank", BLANK_GLYPH_ONLY)
def test_board_refuses_blank_glyph_only_fields(blank):
    board = Board()
    with pytest.raises(FleetError):
        board.add_task(
            "T-blank", "blank", dispatcher="muse", reviewer="wuse",
            assignee="zuse",
            instruction={"text": "do it", "kind": "relay",
                         "source": "muse"},
            deliverables=[blank],
            acceptance_criteria=[{"text": "a", "check": "c"}],
            non_goals=[{"text": "n", "judge": "j"}])
