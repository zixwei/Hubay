"""Batch-1 comms connector doc: official sources + ruled boundary.

Implementation survivor is the Flutter catalog line (PR #317); this
doc records official sources/guardrails only and must not document a
second credential channel. Real-account OAuth is UNKNOWN.

The guard is semantic, not substring-only (wuse FAIL 6394726632 R1,
re-review FAIL 6395044168 R1-A..R1-E): sentence-level negation across
punctuation, banned-context banners and whole-cell in-row negation,
contradictory additions (placement verb x destination, exception
clauses), second-channel env-assignment shapes in any case/fullwidth/
separator variant, and extra table rows in any spacing must all fail,
while the legitimate doc passes with zero false blocks. validate()
is pure so the probe shapes live in-repo as mutation regressions.

Root-cause pipeline (FAIL 6396269920 + 6396858709,口径 #sm354k):
single normalization (HTML-entity decode + NFKC + homoglyph fold
+ format strip + HTML comment join) -> multi-layer decode
(percent/QP/ROT13/base64 incl. short blobs/hex incl. spaced)
-> subject-predicate-polarity clause scrub (CN+EN reinforcing
bans incl. postposed prohibition scrubbed, protected-object
bans kept, sentence-level binding: comma/semicolon splits do
not detach a weakening predicate from its protected subject,
distant revocation bound by anaphora/subject, benign distant
revocation legal)
-> concept判定 (protected-context weakening, source-context
deprecation at sentence level, secret x disclosure/transfer x
any non-local destination, logo substitution, unofficial
automation, scope-by-claim, canonical-host binding) -> one
generic credential-shape scan shared by doc and templates
(*_key names, XML/env/YAML shapes, non-object env values).
No per-variant patches.

Concept-predicate closure (FAIL 6400821904 W1/A4/B4/C4/S4/L4):
window state subject x renewal effect, obligation polarity
(negation and permission/exemption forms), approval pre-send
binding, account/credential exclusivity, source-authority loss
and automation-capability availability are role-class predicates
over scrubbed clauses, invariant to subject synonyms and verb
phrase order; negation scope scrubs by negated harmful concept
(post-hoc approval, extension, sync-out, whitelist exemption),
conditional source-deprecation with a recheck duty stays legal,
and the env entry schema is fail-closed (object entries with
string name/value, or the existing object form). The r10 matrix
(111 cases: core list + same-class siblings) lives in-repo.

Polarity-scope closure (FAIL 6407660357 W2-R/A5-R/B5-R/C5-R/
S5-R/L5-R): one concept-predicate pipeline over subject role x
effect class x polarity. Negated harmful predicates (incl.
postposed prohibition/unavailability and negated source-loss)
are legal and scrubbed by scope; negated protected predicates
(not required / not a rule / not current) and double negation
(并非不能重置) assert the weakening and stay; conditional
source-loss with a recheck duty is legal. Cross-sentence
anaphora binds a pronoun clause to the last protected subject.
Env entries from JSON and YAML normalize through one entry
validator (case-insensitive env key, name grammar, string
value, fleet-placeholder exemption only), so equivalent shapes
get equivalent verdicts. The r11 matrix lives in-repo.

Subject-binding closure (FAIL 6408414547 W3-R/A6-R/B6-R/C6-R/
L6-R, S closed): polarity scrub carries the dropped clause's
subject class into a surviving contrast/coordinate conjunct
that asserts a harmful effect with a permission modal, so
"must not be skipped but may be granted retroactively" keeps
its approval subject; English negated-proposition double
negation (not true that ... cannot) and negated authority
(not authoritative) assert the weakening; cross-sentence
binding is by subject class -- pronoun anywhere, or an
effect-only sentence immediately after its subject sentence;
subject/effect classes are role/quantity classes (quota/
countdown persistence, obligation left-to/merely-encouraged,
exemption availability, approval sampling/delay/send-first,
account serve-whole/hand-over, dozens-of-accounts operation,
guidance authority loss); conditional recheck covers
When-forms with verify-again/before-use duties, and backfill
bans (不得后补 / must not be backfilled) are legal. The r12
matrix lives in-repo.

Polarity single-source closure (FAIL 6408733120 W4-R/A7-R/
B7-R/C7-R/L7-R): the polarity harmful-predicate set is
derived as a superset of every concept effect class (one
definition, below), so a negated concept effect always
scrubs and the capability layer respects negated clauses;
negated-proposition scope covers any proposition-negating
frame (wrong/mistake to say, nobody/no-one can claim,
claiming ... is wrong, CN 说/认为...是错的), not only
not-true/false; effect-only cross-sentence binding
persists across intervening neutral sentences (CN/EN
parity); subject classes are by role (sign-off/签核 =
approval, personal-account/skip-bringing = BYO) and
effect classes by role (approval scope restriction and
batching/frequency, exemption existence, window
persistence/advance, authority freshness, capability
verbs/nouns incl. logins/farm). The r13 matrix lives
in-repo.

Proposition-frame pipeline closure (FAIL 6409534801 W5-R/
A8-R/B8-R/C8-R/L8-R): proposition frames capture their
inner proposition, so frame-internal negators (not true /
not the case / cannot say) are never inner negation, and
one frame x inner-polarity pipeline covers mistaken /
would-be-wrong / not-accurate / denial frames in both
directions; window advance is bound-movement outcome
(movement x direction/later, CN wang-hou x movement,
persistence while conversation continues), approval/BYO
roles are compositional (mian x approval verb, period x
batching, self x approval verb, sign-off verb forms,
obtainable, no-account, yet/nevertheless/however contrast
single-sourced), authority loss is source x not-current
relation with negated forms scrubbed, and capability is
collective/quantity x operate/keep incl. sessions and
CN batch-operation composition. The r14 matrix lives
in-repo.

Outcome/frame/contrast closure (FAIL 6409924238 W6-R/
A9-R/C9-R/L9-R): window bound-movement is outcome
composition (any verb x forward/later/down-the-road/
a-day-per-reply, CN zai-wan/to-tomorrow), proposition
frames are by function (erroneous/fallacy/misconception/
not-right, CN denial by fou-ding and miu-wu closers)
through the same inner-capture pipeline, approval is
compositional (approv* verb forms, self x any approval
verb, scope exemption as own subject, grantable/allow
availability, BYO no-account-needed forms), contrast
segmentation is structural (still/nonetheless splitters
single-sourced, semicolon conjunct may-proceed/allow-
exceptions binds carried subject), capability collective
role is any collective noun x of accounts/logins, and
negation scopes to the governed verb (ban x apply/
request x exemption scrubs, asserted application
blocks). The r15 matrix lives in-repo.

Composition closure (FAIL 6410576317 F10-R/A10-R/A11-R/
C10-R/L10-R): frames are speech/deny verb x evaluative-
predicate polarity x inner polarity (EN+CN, prefix and
suffix shapes from one generated pipeline); BYO is
obligation predicate x account object x negation scope
with governed-verb scoping for without-phrases; a
proceed clause (send subject x permission x proceed/
send verb) weakens only when no approval condition
(after/once/upon/with/subject-to, CN jing/huo-pi hou)
governs its conjunct; collective capability is
quantifier scope over the account noun in either order
x capability verb. Legal mirrors pass by the same
composition, not exemptions. The r16 matrix lives
in-repo.

Stance/event/collective closure (FAIL 6414359884
F12-R/A14-R/A15-R/C12-R): frames compose stance-verb
polarity (believe/doubt/pretend/interrogative/credence,
CN+EN) x inner class over every protected proposition;
BYO obligation is generated from predicate semantics
(expectation/ask/excuse/formality/optionality) x account
object x negation scope incl. nothing/nobody subjects;
proceed binds approval-event completion vs in-progress
state generated from event noun x temporal marker,
across sentences, and amount-conditioned approval is
weakening; collective is account stem x collective
suffix (incl. hao-compounds and EN group nouns/verbs)
with negation/exclusion scope read as legal. The r18
matrix lives in-repo.

Comment-carrier closure (S22-R, comment 7851246337): HTML
comments normalize to two views -- main view deletes each
comment whole (split-token join preserved), unwrap view
strips only the delimiters so comment-inner text is scanned
-- and the same harmful scan runs on both views in the doc
and template channels, either hit failing. Nested, multi-
line, unclosed and entity/fullwidth-delimiter carriers are
covered by delimiter-only stripping, benign/placeholder
comments stay legal, and comment-free input runs one scan.
The r22 matrix lives in-repo. F15-R/A19-R/P19-R wording
enumeration is a known limitation per ruling A, not chased.

Bogus/abrupt carrier + EN binding closure (FAIL 6417645391
S23-R/B23-ENBIND): Cf stripping runs before either comment
view is built, delimiter recognition tolerates whitespace
pollution, and the normalization layer models the full HTML
comment-tokenizer carrier class in both views -- normal,
abrupt (<!--> / <!--->), incorrect-close (--!>), bogus
(<!...>, <?...>, </ non-letter, CDATA-as-bogus) -- main
deleting the whole carrier so split halves join, unwrap
stripping only delimiters so inner text is scanned. The
credential-value binding scan (CN + EN) is single-sourced
and shared by the doc and template channels. The r23 matrix
generates carrier-form x split-position x strong-form in
both channels, plus English-binding x carrier and legal
mirrors.
"""

from connectors_batch1_comms_core import (
    DOC,
    TEMPLATES,
    REPO,
)
from connectors_batch1_comms_validate import (
    validate,
)
from connectors_batch1_comms_corpus import (
    _R10_BAD,
    _R10_ENV_BAD,
    _R10_LEGAL,
    _R11_BAD,
    _R11_ENV_BAD,
    _R11_LEGAL,
    _R12_BAD,
    _R12_LEGAL,
    _R13_BAD,
    _R13_LEGAL,
    _R14_BAD,
    _R14_LEGAL,
    _R15_BAD,
    _R15_LEGAL,
    _R16_BAD,
    _R16_LEGAL,
    _R17_BAD,
    _R17_LEGAL,
    _R18_BAD,
    _R18_LEGAL,
    _R19_BAD,
    _R19_LEGAL,
    _R20_BAD,
    _R20_LEGAL,
    _R22_BAD,
    _R22_TPL_BAD,
    _R22_LEGAL,
    _R22_TPL_LEGAL,
    _R23_BAD,
    _R23_TPL_BAD,
    _R23_CARRIED_BAD,
    _R23_ENBIND_BAD,
    _R23_ENBIND_TPL_BAD,
    _R23_LEGAL,
    _R23_TPL_LEGAL,
)

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in connectors_batch1_comms_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "connectors_batch1_comms_test_part1.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
