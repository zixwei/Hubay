"""强形凭据值判定与熵候选 (move-only 自 app/plugins.py)。"""
from __future__ import annotations

import base64
import binascii
import math
import re
from .labels import (
    _contains_pem_header,
)


_PREFIX_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{10,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}"),
    # Strong-form prefixes match case-insensitively at the
    # one strong-form layer (gate3 Q1): a lowercased
    # AKIA/AIza shape is the same credential shape in
    # every text field and inside placeholders.
    re.compile(r"(?i)\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bAIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"\bya29\.[0-9A-Za-z_-]{10,}"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{20,}"),
    re.compile(r"\bwhsec_[A-Za-z0-9]{10,}"),
    re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{8,}"),
    re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"),
    # Further known vendor key shapes (decision A layer 1:
    # a documented vendor prefix is a strong form, not a
    # descriptive word).
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{10,}"),
    re.compile(r"\bdop_v1_[A-Za-z0-9]{20,}"),
    re.compile(r"\bpypi-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bshpat_[A-Za-z0-9]{16,}"),
    re.compile(r"\bxai-[A-Za-z0-9]{20,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\br8_[A-Za-z0-9]{20,}"),
    re.compile(r"\btvly-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\blin_api_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)\bAKIA[0-9A-Z]{16}\b"),
    # webhook URLs carry the credential in the path itself
    re.compile(r"hooks\.slack\.com/services/[A-Za-z0-9/]{10,}|"
               r"discord(?:app)?\.com/api/webhooks/\d+/"
               r"[A-Za-z0-9_-]{10,}"),
)
_SK_PROSE = re.compile(
    r"(?i)\bsk(?:\s*-\s*|[-_.])[A-Za-z0-9][A-Za-z0-9_.-]{7,}")
_SK_IDENT = re.compile(
    r"(?i)\bsk[-_.](?:(?:ant|proj|live|test)[-_.]?[A-Za-z0-9]{6,}"
    r"|[A-Za-z0-9_-]{20,})")
_JWT = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\."
    r"[A-Za-z0-9_-]{8,}")
_USERINFO = re.compile(r"[A-Za-z][A-Za-z0-9+.-]{0,31}://[^\s/@]+@")
_USERINFO_REL = re.compile(r"(?<![\w/])//[^\s/@:]+:[^\s/@]+@")
_AUTH_SCHEME = re.compile(
    r"(?i)\b(authorization\s*[:=]\s*)?(bearer|basic)\s+"
    r"([A-Za-z0-9._~+/=-]{3,})")
_HEADER = re.compile(
    r"(?i)\b(x-api-key|api-key|cookie|set-cookie)\s*:\s*(\S+)")
# One name shape everywhere: segments joined by any of [-_. \t/+\\]
# (api key / api  key / api\tkey / api.key / api-key / api_key are
# the same name to the judge below, B4-R4b).
# Digit-start protocol names (8021x_code, 2fa_code,
# 3des_key) are names too (B4-R6a-R2-R1-R1): the one
# name shape allows a digit-start segment with a letter.
_NAME = (r"(?:[A-Za-z][A-Za-z0-9]*|[0-9]+[A-Za-z][A-Za-z0-9]*"
         r"|[0-9]+(?=[-_. \t/+\\]+[A-Za-z]))"
         r"(?:[-_. \t/+\\]+[A-Za-z0-9]+){0,5}")
# Assignment, overlapping lookahead scan: "Note: auth: <v>" must not
# let the first pair swallow the credential name as its value.
_ASSIGN = re.compile(
    r"(?=(?<![A-Za-z0-9_-])[\"']?(" + _NAME + r")[\"']?"
    r"\s*[:=]\s*[\"']?([^\s\"',;\]}&?#]+))")
# Flag value: explicit separators (=, :, quoted) capture a value in
# every mode; a bare space-separated word (last group) keeps the
# prose threshold (discussion like "pass --api-key at runtime").
_FLAG = re.compile(
    r"(?<![\w-])-{1,2}([A-Za-z0-9][A-Za-z0-9_.-]*)"
    r"(?:\s*[:=]\s*\"([^\"]+)\"|\s*[:=]\s*'([^']+)'"
    r"|[:=]([^\s\"']+)"
    r"|\s+\"([^\"]+)\"|\s+'([^']+)'"
    r"|\s+([^\s\"']+))?")
# Single pair parser for query / fragment / path parameters in any
# field (B4-R4a): one place judges ?k=v, &k=v, #k=v, ;k=v and the
# colon forms ;k:v / ?k:v, dotted keys included, quoted values
# included. The auth-action exception lives with this parser only.
_PAIR = re.compile(
    r"[?&#;]([A-Za-z0-9][A-Za-z0-9_.\-\[\]]{0,63})\s*[:=]\s*[\"']?"
    r"([^\s&#;\"'<>]+)")
_B64_CANDIDATE = re.compile(r"[A-Za-z0-9+/=_-]{20,}")
_HEX_CANDIDATE = re.compile(r"\b[0-9a-fA-F]{32,}\b")
# Strong value shapes (decision A layer 1): payment / identity
# number forms and high-entropy strings refuse under any name,
# including a descriptive one (gift_card_number=<Luhn number>).
_CARD_CANDIDATE = re.compile(r"(?<![0-9])(?:[0-9][ -]?){12,18}[0-9](?![0-9])")
_SSN_SHAPE = re.compile(r"\b(?!000|666|9[0-9][0-9])[0-9]{3}-"
                        r"(?!00)[0-9]{2}-(?!0000)[0-9]{4}\b")
_IBAN_CANDIDATE = re.compile(r"\b[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}\b")
# Candidate extraction judges the complete token over one
# alphabet (B3-R22): base64 (+/=) and base64url (-_) symbols
# are candidate characters wherever they sit, so a '-'- or
# '_'-led len24 token and a padded token (22 chars + ==,
# 23 + =) are candidates exactly like an alphanumeric-led
# one, with '=' padding counted in the length. The payload
# floor is 22 so the padded forms reach the 24-char judgment
# with their padding; unpadded candidates still need 24.
_ENTROPY_CANDIDATE = re.compile(
    r"[A-Za-z0-9+/_\-]{22,}={0,2}")



def _word_form(seg: str) -> bool:
    """Ordinary English word shape (B4-R25): pronounceable
    alpha segment, vowel ratio and consonant clusters in
    English range. No dictionary, no concept membership:
    lantern / compass / umbrella / butcher / dentist are
    word-form heads; an acronym or random cluster is not."""
    if not seg.isalpha() or not 3 <= len(seg) <= 24:
        return False
    vowels = sum(c in "aeiouy" for c in seg)
    if not 0.16 * len(seg) <= vowels <= 0.85 * len(seg):
        return False
    if any(len(c) > 4 for c in re.findall(r"[^aeiouy]+", seg)):
        return False
    if sum(c in "jqxz" for c in seg) > 2:
        return False
    return True



_ONSETS = {
    "", "b", "c", "d", "f", "g", "h", "j", "k", "l", "m",
    "n", "p", "r", "s", "t", "v", "w", "z", "bl", "br",
    "cl", "cr", "dr", "dw", "fl", "fr", "gl", "gr", "kl",
    "kr", "pl", "pr", "sc", "sk", "sl", "sm", "sn", "sp",
    "st", "sw", "tr", "tw", "thr", "shr", "spr", "str",
    "scr", "squ", "chr", "ph", "sh", "ch", "th", "wh",
    "qu", "gn", "kn", "wr", "ps", "sch", "scl", "spl", "rh", "sq", "gh",
    "fj", "bj", "dj", "gj", "hj", "kj", "lj", "mj", "nj",
    "kh",
    "schn", "schm", "schw", "schr",
    "pj", "rj", "sj", "tj", "vj", "zj", "hl", "thl",
}
_CODAS = {
    "", "b", "c", "d", "f", "g", "k", "l", "m", "n", "p",
    "r", "s", "t", "v", "x", "z", "ck", "ng", "nk", "nd",
    "nt", "mp", "st", "sk", "sp", "ft", "ld", "lf", "lk",
    "lm", "lp", "lt", "rb", "rd", "rf", "rg", "rk", "rl",
    "rm", "rn", "rp", "rs", "rt", "ct", "pt", "xt", "nth",
    "rst", "mpt", "nch", "rch", "lch", "dge", "ll", "ss",
    "ff", "zz", "bb", "dd", "gg", "mm", "nn", "pp", "rr",
    "tt", "cc", "sh", "ch", "th", "ph", "gh", "que",
    "nce", "nse", "rse", "lse", "mse", "nge", "rge",
    "ws", "ls", "rs", "ts", "ks", "ps", "fs", "ms", "ns", "h",
    "ldt", "tl", "ngth", "lfth", "rmth",
    "lve", "rve", "nce", "dth", "rth", "lth", "ght", "w", "lls", "ds", "thm", "mn",
    "bs", "gs", "ms", "ns", "ps", "sth", "rfs", "lfs",
    "xth", "sps", "sts", "sks", "fts", "lts", "rts",
    "scht", "rscht", "sm", "nc",
    "nts", "nds", "mps", "nks", "ngs", "rds", "rks",
    "lps", "rps", "cts", "pts", "xts", "sch", "tch",
}



def _ordinary_form(seg: str) -> bool:
    """Ordinary English phonotactics (B4-R28): legal
    onset / coda clusters around vowel nuclei. Acronym
    shapes (ospf / ldap / rfid / cdma kin) carry
    illegal clusters and are not ordinary forms;
    ordinary nouns (crocus / fjord / nightstand kin,
    compounds split by the caller) are."""
    if not seg.isalpha() or not 3 <= len(seg) <= 24:
        return False
    if not any(c in "aeiouy" for c in seg):
        return False
    parts = re.split(r"([aeiouy]+)", seg.replace("qu", "k"))
    # parts: cluster, vowel, cluster, vowel, ..., cluster
    clusters = parts[::2]
    if clusters[0] not in _ONSETS:
        return False
    if clusters[-1] not in _CODAS:
        return False
    for cluster in clusters[1:-1]:
        if len(cluster) <= 1:
            continue
        if cluster in _ONSETS or cluster in _CODAS:
            continue
        if not any(cluster[:i] in _CODAS
                   and cluster[i:] in _ONSETS
                   for i in range(1, len(cluster))):
            return False
    return _word_form(seg)



def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def _iban_ok(text: str) -> bool:
    rearranged = text[4:] + text[:4]
    numeric = "".join(str(int(c, 36)) for c in rearranged)
    return int(numeric) % 97 == 1


_COMMON_BIGRAMS = set(
    "th he in er an re on at en nd ti es or te of ed is it al "
    "ar st to nt ng se ha as ou io le ve co me de hi ri ro ic "
    "ne ea ra ce li ch ll be ma si om ur ca el ta la ns di fo "
    "ho pe ec pr no ct us ac ot il tr ly nc et ut ss so rs un "
    "lo wa ge ie wh ki pa im ol rt iv ia ad fe po ga ul ni ts "
    "mo ow ag ex ai au ei ui qu ck ph gh sh wr kn gn mb "
    "ex".split())

_COMMON_TRIGRAMS = set(
    "the and ing ion tio ent ere her ter est ers ati hat ate "
    "his con res ver all ons nce men ith ted pro thi wit are "
    "ess not ive was ect rea com eve per int sta cti ica ist "
    "ear ain one our iti rat ine ile ize yze chr oni reg try "
    "sch mig ste ini tia liz rel sio bui pha par poi pat can "
    "did fin ser pus han fet ema jso dat qui ckl exe cut que "
    "jir exp ort max imi qua lit syn eco sys tem pip eli "
    "lin tra ans for orm dat bas wor flo han dle man age "
    "ser vic pla gro bal loc rem ote net wor kfl ow ren "
    "end nde der ins nst tal lle led str tru ruc uct ctu "
    "tur ure con fig ura tio set tin ngs sch edu les bac "
    "ack ckg kgr rou oun und che hec eck cks ksu sum dig "
    "ige ges ava ila abl ble wor kfl rep lic pro vid der".split())


def _word_like(token: str) -> bool:
    """Structure half of the entropy judgment, one rule for
    B3/B4: a candidate passes only when camel / separator
    splitting cuts it into at least two word-shaped alpha
    segments (synchronizePluginRegistryEntries2026,
    background_update_scheduler_2026,
    src/components/UserProfileSettingsPanel,
    version20261218build00012345). Segment shape is English
    phonotactics, no dictionary: mean segment length, vowel
    ratio (y counts, synchronize / registry / ecosystem),
    consonant clusters (background / synchronize carry a
    4-cluster, downstream a 5-cluster; excess over 3 is
    budgeted across the token), at most one single-letter
    segment, acronym segments bounded (an all-upper
    separator-delimited name is judged as words, not
    acronyms), digit runs by position and share (version /
    step / build-stamp infixes are legal structure,
    B4-R21), and an entropy ceiling that follows length:
    word-shaped identifiers repeat common letters, random
    strings do not, whatever segments they split into.
    A single segment passes only as a long word with a
    digit tail under a tight entropy ceiling
    (internationalization2026); a bare single-class random
    string (pure lower / upper / digit) cannot pass on
    vowel ratio or class count (B3-R20), and a long camel
    identifier is not refused for its total length or
    segment count (B4-R20)."""
    core = token.strip("_-/+=")
    parts = [p for p in re.split(r"[-_/+.]+", core) if p]
    segments = []
    for part in parts:
        # split camel humps and letter/digit boundaries
        segments.extend(re.findall(
            r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+|[0-9]+", part))
    alpha = [seg for seg in segments if seg.isalpha()]
    digits = [seg for seg in segments if seg.isdigit()]
    if len(alpha) == 1 and digits:
        # Single long word plus a year/stamp tail
        # (internationalization2026, B4-R21): judged on the
        # segment's own structure -- length, vowel ratio,
        # consonant clusters, and a tight entropy ceiling a
        # random single-class string of the same length does
        # not meet. No digit tail, no single-segment pass, so
        # B3 single-class random strings still refuse.
        seg = alpha[0].lower()
        if len(seg) < 16 or not (
                alpha[0].islower() or alpha[0].istitle()
                or alpha[0].isupper()):
            return False
        vowels = sum(c in "aeiouy" for c in seg)
        if not 0.32 * len(seg) <= vowels <= 0.58 * len(seg):
            return False
        if any(len(c) > 3
               for c in re.findall(r"[^aeiouy]+", seg)):
            return False
        if len(digits) > 2 or sum(len(d) for d in digits) > 8:
            return False
        stripped = re.sub(r"[-_/+.=]", "", core)
        n = len(stripped)
        entropy = -sum((stripped.count(c) / n)
                       * math.log2(stripped.count(c) / n)
                       for c in set(stripped))
        return entropy <= 3.9
    if len(alpha) == 1 and not digits:
        # Long fused descriptive name (B4-R39):
        # polypropylenecuttercount kin is one ordinary
        # compound segment, judged like the long word +
        # digit tail above -- ordinary phonotactics,
        # vowel ratio and a tight entropy ceiling a
        # random single-class string does not meet.
        seg = alpha[0].lower()
        if len(seg) < 22 or not alpha[0].islower():
            return False
        if not _ordinary_form(seg):
            return False
        vowels = sum(c in "aeiouy" for c in seg)
        if not 0.32 * len(seg) <= vowels <= 0.58 * len(seg):
            return False
        n = len(seg)
        entropy = -sum((seg.count(c) / n)
                       * math.log2(seg.count(c) / n)
                       for c in set(seg))
        return entropy <= 3.9
    if len(alpha) < 2:
        return False
    if digits and len(parts) == 1 and all(
            seg.islower() for seg in alpha) and not (
            sum(len(seg) for seg in alpha) >= 12
            and sum(len(seg) for seg in alpha)
            / len(alpha) >= 4.5):
        # Digit-separated all-lowercase runs are the random
        # LD shape, not an identifier: legal digit-infix
        # identifiers carry camel humps or separators
        # (releaseVersion1Build20261218,
        # release_version_1_build_20261218). The single long
        # word + year shape is judged above.
        return False
    if sum(1 for seg in alpha if len(seg) == 1) > 1:
        return False
    upper = [seg for seg in alpha
             if len(seg) >= 2 and seg.isupper()]
    # BACKGROUND_UPDATE_SCHEDULER_2026 is words in caps, not
    # a run of acronyms; judge its segments as words below.
    caps_words = len(parts) >= 2 and all(
        seg.isupper() for seg in alpha if len(seg) >= 2)
    if not caps_words and (len(upper) > 2 or sum(
            1 for seg in upper if len(seg) == 2) > 1):
        return False
    if len(parts) == 1 and any(len(seg) > 6 for seg in upper):
        return False
    alpha_len = sum(len(seg) for seg in alpha)
    if alpha_len / len(alpha) < 3.3:
        return False
    if sum(len(seg) for seg in alpha
           if len(seg) >= 3) < 0.8 * alpha_len:
        return False
    excess = 0
    vowelless3 = 0
    for seg in alpha:
        if len(seg) == 1:
            continue
        if seg.isupper() and not (caps_words and len(seg) >= 4):
            continue  # acronym segment, bounded above
        low = seg.lower()
        if len(seg) >= 6 and not any(c in "aeiouy" for c in low):
            return False
        if 4 <= len(seg) <= 5 and not any(
                c in "aeiouy" for c in low):
            # short acronym segment (http, xlsx, xsd): bounded
            # count, judged with the word segments around it
            vowelless3 += 1
        if len(seg) == 3 and not any(c in "aeiouy" for c in low):
            vowelless3 += 1
        for cluster in re.findall(r"[^aeiouy]+", low):
            if len(cluster) > 5:
                return False
            excess += max(0, len(cluster) - 3)
    if vowelless3 > 2 or excess > 4:
        return False
    # Acronym segments (HTTP, http, xlsx) carry no vowels by
    # construction; they do not dilute the word segments'
    # vowel ratio.
    word_alpha = [seg for seg in alpha if not (
        len(seg) <= 5 and not any(
            c in "aeiouy" for c in seg.lower()))]
    vowels = sum(c in "aeiouy" for seg in word_alpha
                 for c in seg.lower())
    if word_alpha and vowels < 0.24 * sum(
            len(seg) for seg in word_alpha):
        return False
    # Rare-letter density: English word segments carry at
    # most a couple of j/q/x/z letters across a whole
    # identifier (synchronize, exception); random segments
    # that split word-shaped accumulate them.
    rare = sum(c in "jqxz" for seg in alpha
               for c in seg.lower())
    if rare > 5 and rare > 0.18 * alpha_len:
        return False
    # Digit runs judge by position and share, not a count cap
    # (B4-R21): version / step / build-stamp infixes
    # (releaseVersion1Build20261218,
    # version2Point0ReleaseNotes2026) are legal structure.
    # Bounded runs, bounded total, and digits stay the minor
    # share beside the word segments.
    if len(digits) > 6 or any(len(d) > 8 for d in digits):
        return False
    stripped = re.sub(r"[-_/+.=]", "", core)
    if alpha_len < 0.35 * len(stripped):
        return False
    digit_len = sum(len(d) for d in digits)
    if digit_len > 18 or digit_len > 0.85 * alpha_len:
        # Long stamp runs beside long word segments
        # (version20261218build00012345) stay legal.
        if not (all(len(d) >= 4 for d in digits)
                and alpha_len / len(alpha) >= 4.5
                and digit_len <= 18):
            return False
    n = len(stripped)
    ceiling = (4.45 if n < 29 else 4.55 if n < 33
               else 4.65 if n < 41 else 4.75)
    entropy = -sum((stripped.count(c) / n)
                   * math.log2(stripped.count(c) / n)
                   for c in set(stripped))
    if entropy > ceiling:
        return False
    if len(alpha) >= 3 and not (
            len(parts) > 1 and all(
                seg.islower() for seg in alpha)):
        # Camel n-gram structure (B4-R23): thresholds
        # calibrated on legal vs syllable-random generation
        # sets; long-segment real-word identifiers carry
        # rare-letter words with dipping scores.
        bigrams = [seg.lower()[i:i + 2]
                   for seg in alpha if len(seg) >= 3
                   and not seg.isupper()
                   for i in range(len(seg) - 1)]
        bigram_hits = sum(b in _COMMON_BIGRAMS
                          for b in bigrams)
        trigrams = [seg.lower()[i:i + 3]
                    for seg in alpha if len(seg) >= 4
                    and not seg.isupper()
                    for i in range(len(seg) - 2)]
        trigram_hits = sum(t in _COMMON_TRIGRAMS
                           for t in trigrams)
        # Long-segment identifiers (mean segment >= 6.5
        # with an 8+ segment: visualizeJupyterNotebooks,
        # photographZebraXylophone kin) carry rare-letter
        # real words whose n-gram scores dip; short-segment
        # pronounceable random camel keeps the strict pair.
        long_segment = alpha_len / len(alpha) >= 6.5 and \
            max(len(seg) for seg in alpha) >= 8
        bigram_floor = 0.36 if long_segment else 0.44
        trigram_floor = 0.05 if long_segment else 0.15
        if bigrams and bigram_hits < bigram_floor * len(bigrams):
            return False
        if trigrams and trigram_hits < \
                trigram_floor * len(trigrams):
            return False
    return True


def _high_entropy(token: str) -> bool:
    """Entropy + structure, unified (B3/B4-R20): a candidate
    of 24+ chars refuses unless it is word-like structure
    above, a hex checksum carrying a hex letter (pure-digit
    strings are not checksums and refuse like any other
    single-class random string), a UUID, or a plainly
    patterned repeat (entropy under 2, e.g. a redaction
    run). There is no character-class gate and no
    single-class entropy threshold to slip under: the
    structure judgment is the only pass, so single-class
    and multi-class random strings refuse alike."""
    if re.fullmatch(r"[0-9a-fA-F]+", token) and \
            re.search(r"[a-fA-F]", token):
        return False
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
                    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                    r"[0-9a-fA-F]{12}", token):
        return False
    if _word_like(token):
        return False
    n = len(token)
    entropy = -sum((token.count(c) / n)
                   * math.log2(token.count(c) / n)
                   for c in set(token))
    return entropy >= 2.0


def _strong_value_shape(text: str, mode: str) -> bool:
    if _SSN_SHAPE.search(text):
        return True
    for m in _CARD_CANDIDATE.finditer(text):
        digits = re.sub(r"[^0-9]", "", m.group(0))
        if 13 <= len(digits) <= 19 and len(set(digits)) > 1 \
                and _luhn_ok(digits):
            return True
    for m in _IBAN_CANDIDATE.finditer(text):
        if _iban_ok(m.group(0)):
            return True
    if mode != "identifier":
        for m in _ENTROPY_CANDIDATE.finditer(text):
            token = m.group(0)
            # No length ceiling (B3-R24): a long candidate
            # judges whole when word-shaped, otherwise in
            # 48-char chunks, so a 73/80/96-char random
            # string refuses exactly like a 72-char one and
            # scanning stays linear. Unpadded candidates
            # need 24 chars; '=' padding counts toward the
            # 24 (22 + ==, 23 + =) with a 22-char payload
            # floor.
            payload = token.rstrip("=")
            if len(token) < 24 or len(payload) < 22:
                continue
            if len(token) <= 72:
                if _high_entropy(token):
                    return True
            elif not _word_like(token):
                # Structured long candidate (flag/path chain
                # concatenated in args joins): separator
                # parts are short word segments, no part is
                # itself a high-entropy string. A separator-
                # less random long string, or one whose parts
                # are random, refuses by chunk entropy.
                parts = [part for part in re.split(
                    r"[-_/+=]+", token) if part]
                # Structured means word-shaped parts, not
                # merely short parts (B3-R25): separator-
                # joined random parts are one strong form
                # with the separators removed.
                structured = len(parts) >= 3 and all(
                    len(part) <= 4
                    or _word_like(part)
                    or (len(part) <= 16 and part.isalpha()
                        and _word_form(part.lower()))
                    or (len(part) <= 16 and re.fullmatch(
                        r"[A-Za-z]+[0-9]+", part)
                        and (len(re.match(
                                r"[A-Za-z]+", part).group(0)) <= 4
                             or _word_form(
                                re.match(r"[A-Za-z]+", part)
                                .group(0).lower())))
                    or part.isdigit()
                    for part in parts)
                if not structured and any(
                        _high_entropy(token[i:i + 48])
                        for i in range(0, len(token) - 23, 24)):
                    return True
        # Separator-joined long tokens judge with the
        # separators removed, same pipeline as the
        # separatorless form (B3-R25): '-' / '_' / '/' /
        # '+' / '=' joins of random parts refuse exactly
        # like the stripped string; a word-shaped joined
        # identifier (background-update-scheduler-...)
        # passes on word shape, whatever the separator.
        # Token-wise with a length cap: a separatorless
        # long run never enters the regex, and a huge
        # joined token judges on its first 1024 chars
        # (stripped >= 48 is decided long before that),
        # so scanning stays linear (B3-R25 perf).
        sep_tokens = []
        for raw in re.split(r"[\s\"'<>]+", text):
            if len(raw) >= 48 and any(
                    c in raw for c in "-_/+="):
                sep_tokens.extend(re.findall(
                    r"[A-Za-z0-9]++(?:[-_/+=][A-Za-z0-9]++)+",
                    raw[:1024]))
        for token in sep_tokens:
            stripped = re.sub(r"[-_/+=]", "", token)
            if len(stripped) < 48:
                continue
            if not _word_like(token):
                if _high_entropy(stripped):
                    return True
                continue
            # Syllable-random parts split word-shaped but
            # carry no English trigram structure; a real
            # word-segment identifier does (same floors as
            # the camel n-gram judgment in _word_like).
            parts = [part.lower() for part in re.split(
                r"[-_/+=]", token) if part.isalpha()]
            trigrams = [part[i:i + 3] for part in parts
                        if len(part) >= 4
                        for i in range(len(part) - 2)]
            if trigrams and sum(
                    t in _COMMON_TRIGRAMS
                    for t in trigrams) < 0.12 * len(trigrams) \
                    and _high_entropy(stripped):
                return True
        # Dotted segments judge joined, scanned token-wise
        # so a long dotless run stays linear (no regex
        # backtracking over segment lengths). Segment
        # length 1 is a candidate segment (B3-R25) and
        # there is no joined-length ceiling; legal dotted
        # forms (version / domain / filename / path / IP /
        # semver) stay out by joined length or word shape
        # in _high_entropy.
        for token in re.split(r"[\s\"'<>]+", text):
            if "." not in token:
                continue
            token = token.strip(".,;:()[]{}")
            segs = token.split(".")
            if len(segs) < 2 or not all(
                    1 <= len(seg) and re.fullmatch(
                        r"[A-Za-z0-9+/\-_]+", seg)
                    for seg in segs):
                continue
            joined = token.replace(".", "")
            # Word-shaped dotted segments (version stamps:
            # release-2026.12.18-build-000123) carry segment
            # evidence like every other entropy arm (P13).
            subsegs = [sub for seg in segs
                       for sub in re.split(r"[-_]", seg) if sub]
            if all(seg.isdigit() or _ordinary_form(seg.lower())
                   or len(seg) <= 3 for seg in subsegs) and any(
                    seg.isalpha() and _ordinary_form(seg.lower())
                    for seg in subsegs):
                continue
            if len(joined) >= 24 and _high_entropy(token):
                return True
    return False


def _decoded_candidates(text: str):
    """Base64/hex blobs that decode to printable text, for one
    bounded re-scan. Only a credential shape in the decoded text
    refuses; an opaque blob by itself does not."""
    out = []
    # rot13 is another encoding layer: re-scan only when the
    # decoded text actually carries a strong prefix shape, so
    # ordinary prose never recurses.
    import codecs
    rotated = codecs.decode(text, "rot_13")
    if rotated != text and (re.search(
            r"(?i)sk[-_.]|gh[pousr]_|AKIA|AIza|"
            r"xox[baprs]-|glpat-|github_pat_",
            rotated) or _contains_pem_header(rotated)):
        out.append(rotated)
    for cand in _B64_CANDIDATE.findall(text):
        token = cand.strip("-_=")
        if len(token) < 20 or token.isalpha():
            continue
        padded = token + "=" * (-len(token) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = decoder(padded)
            except (binascii.Error, ValueError):
                continue
            try:
                decoded = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if decoded and all(c.isprintable() or c in "\n\t"
                               for c in decoded):
                out.append(decoded)
            break
    for cand in _HEX_CANDIDATE.findall(text):
        if len(cand) % 2:
            cand = cand[:-1]
        try:
            decoded = bytes.fromhex(cand).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if decoded and all(c.isprintable() for c in decoded):
            out.append(decoded)
    return out
