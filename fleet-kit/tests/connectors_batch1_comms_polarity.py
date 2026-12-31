"""Polarity, proposition-frame and subject/effect-class layer for the
batch-1 comms semantic guard. Move-only split by domain into
connectors_batch1_comms_polarity_{scrub,compose,frame,clause,
classes}; this facade re-exports every original name so the
import surface is unchanged. _HARMFUL / _HARMFUL_PREDICATE are
widened in place at the end of the classes segment (effect-class
union) and earlier functions read them as globals at call time,
exactly as in the original single file: the wiring below injects
the final union namespace into every segment module before any
call, preserving that lookup.
Move-only split from test_connectors_batch1_comms.py; logic unchanged.
"""
import functools
import re
from connectors_batch1_comms_core import (
    AFFIRMATIVE,
)
import connectors_batch1_comms_polarity_scrub as _scrub_mod
import connectors_batch1_comms_polarity_compose as _compose_mod
import connectors_batch1_comms_polarity_frame as _frame_mod
import connectors_batch1_comms_polarity_clause as _clause_mod
import connectors_batch1_comms_polarity_classes as _classes_mod
from connectors_batch1_comms_polarity_scrub import (
    _CONTRAST_SRC,
    _CONTRAST,
    _REINFORCE_NEGATOR,
    _HARMFUL,
    _PROTECTED_OBJECT,
    _scrub_reinforcing,
    _GLOBAL_CONCEPT,
    _PROTECTED_CTX,
    _WEAKENING,
    _SOURCE_CTX,
    _DEPRECATION,
    _SECRET_SUBJ,
    _TRANSFER,
    _LOGO_REVERSAL,
    _scrub_conditional_recheck,
)
from connectors_batch1_comms_polarity_compose import (
    _HARMFUL_PREDICATE,
    _NEGATOR,
    _APPROVAL_NOUN_CN,
    _APPROVAL_NOUN_EN,
    _APPROVAL_EVENT_CN,
    _APPROVAL_CONDITION,
    _APPROVAL_ANTI,
    _PROCEED,
    _PROCEED_NEGATED,
    _segments,
    _SEND_VERB,
    _proceed_weakening,
    _OBLIGATION_ADJ_NEG,
    _OBLIGATION_NOUN,
    _BYO_WEAKENING,
    _WITHOUT_ACCOUNT,
    _WITHOUT_REINFORCING,
    _WITHOUT_PERMISSION,
    _byo_weakening,
    _ACCOUNT_STEM_CN,
    _COLLECTIVE_NOUN_CN,
    _COLLECTIVE_NOUN_EN,
    _COLLECTIVE_COMPOUND,
    _COLLECTIVE_Q,
    _CAPABILITY_VERB,
    _ACCOUNT_NOUN,
    _scrub_collective_legal,
    _capability_collective,
)
from connectors_batch1_comms_polarity_frame import (
    _EVAL_NEG_EN,
    _EVAL_POS_EN,
    _EVAL_NEG_CN,
    _EVAL_POS_CN,
    _SPEECH_EN,
    _DENY_EN,
    _SPEECH_CN,
    _DENY_CN,
    _EVAL_NEG_EN_RE,
    _EVAL_POS_EN_RE,
    _EVAL_NEG_CN_RE,
    _EVAL_POS_CN_RE,
    _EVAL_NEUTRAL,
    _EVAL_NEG_MORPH,
    _eval_polarity,
    _frame_patterns,
    _PROP_FRAMES,
    _FRAME_HINT,
    _INNER_NEG,
    _PROTECTED_PREDICATE,
    _PROTECTED_AFFIRMATIVE,
    _DOUBLE_NEGATION,
    _prop_frame,
    _inner_class,
    _frame_verdict,
    _double_negation,
)
from connectors_batch1_comms_polarity_clause import (
    _PROTECTED_NEGATION,
    _clause_reinforcing,
    _CARRY_SUBJECTS,
    _PERMISSION,
    _protect_frame_sentences,
    _restore_frame_sentences,
    _polarity_scrub,
)
from connectors_batch1_comms_polarity_classes import (
    _WINDOW_SUBJECT,
    _REPLY_TRIGGER,
    _WINDOW_EFFECT,
    _BYO_SUBJECT,
    _OBLIGATION_WEAKENING,
    _EXEMPTION,
    _REQUIREMENT_SUBJECT,
    _APPROVAL_SUBJECT,
    _APPROVAL_WEAKENING,
    _ACCOUNT_SUBJECT,
    _SHARING_EFFECT,
    _NONOWN_ACCOUNT,
    _KEY_SUBJECT_EN,
    _KEY_PLACEMENT_CN,
    _KEY_PLACEMENT_EN,
    _SOURCE_SUBJECT,
    _AUTHORITY_LOSS,
    _CAPABILITY,
    _ANAPHORIC,
    _EXEMPTION_AVAILABLE,
    _SUBJECT_CLASSES,
    _EFFECT_CLASSES,
    _EFFECT_UNION,
    _HARMFUL_PREDICATE,
    _HARMFUL,
)

# Wiring (split only, no logic change): in the original single
# file every function resolved cross-domain names, and the final
# widened _HARMFUL / _HARMFUL_PREDICATE, as module globals at
# call time. Inject the union namespace (segment order, widened
# classes values last) into every segment module so the verbatim
# bodies keep that exact lookup.
_SEGMENT_MODS = (_scrub_mod, _compose_mod, _frame_mod,
                 _clause_mod, _classes_mod)
_union = {}
for _mod in _SEGMENT_MODS:
    _union.update({k: v for k, v in vars(_mod).items()
                   if not k.startswith("__")})
for _mod in _SEGMENT_MODS:
    vars(_mod).update(_union)
del _union, _mod

# Wiring (split only, no logic change): in the original single file
# core functions _negated_at / _template_view_bad resolved these
# names as module globals at call time. Inject them into the core
# namespace so the verbatim bodies keep that exact lookup.
import connectors_batch1_comms_core as _core

_core._WEAKENING = _WEAKENING
_core._scrub_reinforcing = _scrub_reinforcing
_core._scrub_conditional_recheck = _scrub_conditional_recheck
_core._polarity_scrub = _polarity_scrub
