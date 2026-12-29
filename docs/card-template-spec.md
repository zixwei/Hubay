# Card template spec （卡模板规格）

Status: descriptive spec of the shipped implementation at the time of
writing. It unifies two surfaces that previously were documented only
in fragments (`docs/P0-FLEET.md` six-field section,
`docs/group-collab-modes.md` commander section). Where this document
and the code disagree, the code and its tests win; fix this document
in the same PR that changes the behavior.

Machine-readable schema for the dispatch-time card:
`docs/card-template.schema.json`, pinned to the validators by
`fleet-kit/tests/test_card_template_spec.py`.

## 1. One card, two entry points

A fleet task card is the unit of async dispatch: dispatchers dispatch
cards, not chat messages. The same six-field content enters through
two entry points:

| Entry point | Route / caller | Validator | Card required? |
|---|---|---|---|
| Fleet board card | `POST /fleet/tasks` (`FleetTaskIn`) | `Board._validate_six_field` (`octopus/fleet/board.py`) | No — all-or-none; an all-empty card is a legacy card |
| Commander assignment | `POST /group-chats/{id}/collab-runs`, mode `commander`, `assignments[].card` | `review_flow.validate_commander_card` (`fleet-kit/app/review_flow.py`) | Yes — no card = invalid dispatch (400, nothing stored) |

Commander cards land on the fleet board before any hub dispatch
(`group_collab._create_commander_cards`, card id `T-cmd-...`,
reviewer = commander, assignee = the assigned agent), so both entry
points converge on one stored card shape (`octopus/fleet/models.py`
`Task`).

## 2. The six fields

Four fields are supplied at creation; two are lifecycle fields the
board maintains. The commander template names the lifecycle pair in
its creation-time form (`change_record`, `conclusion_binding`) plus a
lease bound.

| # | Field | Creation shape | Stored as | Meaning |
|---|---|---|---|---|
| 1 | `instruction` | `{text, kind, source}` | `Task.instruction` | The instruction. `kind=original` is the owner's verbatim words and requires `source=user\|owner`; `kind=relay` is a member paraphrase and must name that member as `source`. A relay is never judged as the owner's words. |
| 2 | `deliverables` | non-empty `list[str]`, each non-blank | `Task.deliverables` | What must exist at delivery. |
| 3 | `acceptance_criteria` | non-empty list of `{text, check}` | `Task.acceptance_criteria` | `check` is how the criterion is measured; a criterion without a measurement method is not a criterion. |
| 4 | `non_goals` | non-empty list of `{text, judge}` | `Task.non_goals` | `judge` is how a violation is decided. |
| 5 | `change_record` (commander) / `change_log` (board) | commander: `{change, impact}`; board: appended by amend | `Task.change_log[]` entries `{at, by, change, impact, instruction_version}` | Every instruction amendment records what changed and its impact scope, and bumps `instruction_version`. |
| 6 | `conclusion_binding` (commander) / `conclusion` (board) | commander: `{instruction_version, head, invalidation}`; board: bound at deliver/review | `Task.conclusion` `{instruction_version, head, verdict, by, stale}` | A conclusion is valid only for the exact instruction version + head it was made against; an amendment or a different head makes it stale. |

Plus, commander only: `lease_minutes`, an int in `[5, 240]`
(default 60; G-36 lease at most 4 h). Board claim leases are chosen
at claim time (`POST /fleet/tasks/{id}/claim`, `lease_minutes`
1-240) and are not part of the stored six fields.

### Validation rules (both validators)

- Unknown fields are refused at every level (card, instruction,
  criterion, non-goal, change record, conclusion binding). There is
  no free-form extension field; add fields by changing this spec,
  the schema, and both validators together.
- Every string must be non-blank at both entry points; blank includes
  whitespace-only and blank-glyph-only text (zero-width / format /
  private-use / unassigned code points, standalone combining marks).
  Both validators share one blank predicate
  (`octopus/fleet/board.py` `visible_text`).
- `instruction.kind` is exactly `original` or `relay`, with the
  source rules in the table above. The commander validator
  canonicalizes `kind`/`source` through the structured-guard
  normalization layer (NFKC, confusable folding, encoding fixpoint)
  and stores the canonical form; unfoldable-script spellings are
  refused rather than stored as a visual impersonation. The board
  path stores `source` verbatim, so it requires the already-canonical
  form (lowercase ASCII alphanumeric segments joined by `-`/`_`/`:`):
  any variant spelling of
  `user`/`owner` (case, fullwidth, zero-width, separators, encoded or
  confusable forms) is refused at creation, and a stored non-canonical
  source fails the partial-card gate closed.
- Board path is all-or-none: if any of fields 1-4 carries content,
  all four are required and well-shaped; all-empty is a legacy card
  and keeps legacy behavior. An explicitly supplied but blank
  instruction is a bad shape, not a legacy card.
- Commander path requires all six fields plus the lease bound;
  a missing or malformed card is a 400 and stores nothing.

## 3. Lifecycle and machine gates

- **Claim** locks the instruction version: the claimer may pass
  `instruction_version` + `restatement`; a version mismatch is
  refused. `priority` (int in `[-100, 100]`) orders the claim pool;
  a `blocking_release` （堵版） card blocks claiming lower-priority
  cards. `unresolved` items block claim, deliver, and accept.
- **Amend** (`POST /fleet/tasks/{id}/amend`, `{change, impact, ...}`):
  only the dispatcher, the reviewer, or the owner principal; never
  the current holder/executor. Terminal DONE/VOID cards cannot be
  amended. Only the owner principal may set `kind=original`.
  Each amendment appends to `change_log`, bumps
  `instruction_version`, and marks any existing conclusion stale.
- **Deliver / review**: the conclusion binds instruction version +
  head. Review accept refuses a stale or head-mismatched conclusion.
  The executor can never accept its own card (reviewer != assignee
  is enforced at creation on every path).
- **Merge gate** (`GET /fleet/tasks/{id}/merge-gate?head=<sha>`):
  ok only for a DONE card whose conclusion verdict is `accepted`,
  bound to the exact head and current instruction version, with no
  unresolved items. Delivered-not-accepted and returned-for-changes
  never pass.
- **Partial / wiped cards fail closed**: a card that once carried
  six-field content but now reads partial or all-empty (decode
  coercion, hand-edited storage) blocks review accept and the merge
  gate until the fields are restored and re-reviewed. A true legacy
  card (never carried six-field content) is unaffected.
- **Category mark**: `category` is `""` (ordinary), `payment`, or
  `r01`. An unmarked card whose text hits a payment/R-01 keyword is
  refused until the creator marks it or passes
  `confirm_category=true`. The mark decides expiry/reassign
  behaviour only; it is not, and never substitutes for, R-01 consent.

## 4. Example (commander dispatch card)

```json
{
  "instruction": {
    "text": "修 Skillpedia Deploy, 按 #98 口径",
    "kind": "relay",
    "source": "muse"
  },
  "deliverables": ["PR with frontmatter fix, CI green"],
  "acceptance_criteria": [
    {"text": "Deploy workflow success", "check": "exact-head check-runs"}
  ],
  "non_goals": [
    {"text": "不放松 audit", "judge": "diff 无 audit 阈值变更"}
  ],
  "change_record": {"change": "initial dispatch", "impact": "new card"},
  "conclusion_binding": {
    "instruction_version": 1,
    "head": "pending",
    "invalidation": "amendment or new head voids the conclusion"
  },
  "lease_minutes": 60
}
```

The board entry point takes fields 1-4 in the same shapes inside
`POST /fleet/tasks`, alongside `task_id`, `title`, `reviewer`,
`assignee`, `priority`, `blocking_release`, `unresolved`, and
`category`.

## 5. Known gaps (documented, not yet fixed)

1. **Commander lifecycle fields are flattened, not structured.**
   `_create_commander_cards` maps fields 1-4 onto the board card
   structurally, but `change_record`, `conclusion_binding`, and
   `lease_minutes` are joined into the `acceptance` string
   (`snapshot.acceptance`). They do not seed `Task.change_log`,
   `Task.conclusion`, `Task.instruction_version`, or the claim
   lease. Until this is wired, the commander `conclusion_binding`
   is advisory text; the binding that gates merge is the one the
   board records at deliver/review.
2. **No CLI creation path.** `fleet-kit/scripts/agent_connect.py`
   can read the board and claim/handoff/complete, but has no
   subcommand to create a six-field card; creation is HTTP-only.
3. **Two names for fields 5-6.** `change_record`/`conclusion_binding`
   (commander creation) vs `change_log`/`conclusion` (board stored).
   This spec treats them as creation vs stored forms of the same
   fields; renaming either side is a breaking API change and needs
   its own card.

## 6. Conformance

- `fleet-kit/tests/test_six_field_task_card.py` — board validator,
  gates, partial/wiped fail-closed, amend, merge gate.
- `fleet-kit/tests/test_review_flow_card1.py` — commander template,
  structured guard, mention disambiguation variant matrices.
- `fleet-kit/tests/test_card_template_spec.py` — pins
  `docs/card-template.schema.json` to both validators: schema
  example validates, every required field is really required,
  unknown fields are refused, and the four creation fields land on
  a board card unchanged. It also pins cross-validator parity:
  relay-source owner-impersonation spellings are refused at both
  entry points, canonical relay sources and `original` +
  `user`/`owner` still pass, and blank-glyph-only text is refused
  in every commander text field and on the board path.

Real-device behaviour of card display in the desktop app is UNKNOWN
until verified on a real device; this spec covers the API and board
semantics only.
