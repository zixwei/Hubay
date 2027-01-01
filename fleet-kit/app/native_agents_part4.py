def _needs_dp_matcher(product: str) -> bool:
    """Route to DP when enumeration would be capped
    (incomplete, C1) or exponential (C4): >8 leet symbols
    or digits, >6 multi-character leet occurrences, long
    labels, or an estimated reading-combination count past
    a small budget. Counts are taken after the fold
    pipelines so fold-created symbols/digits count too."""
    if len(product) > 256:
        return True
    protected = _protect(product, strip_pua=True)
    variants = [_unprotect(piped)
                for piped in _fold_pipelines(protected)]
    variants.append(product)
    for value in variants:
        symbols = sum(
            1 for ch in value
            if ch in _LEET_SYMBOL_READINGS
            or unicodedata.category(ch) in ("Ps", "Pi"))
        digits = sum(1 for ch in value if ch in "0123456789")
        multi = len(_MULTI_LEET_RE.findall(value))
        if symbols > 8 or digits > 8 or multi > 6:
            return True
        sixes = value.count("6")
        qualifiers = sum(1 for ch in value if ch in "()[]{}\"'")
        # Euro signs carry a fourth (fold) reading (D1).
        euros = sum(value.count(ch)
                    for ch in _LEET_SYMBOL_EXTRA_READINGS)
        combos = (3 ** (symbols - euros) * 4 ** euros
                  * 3 ** digits * 2 ** multi
                  * 2 ** sixes * (qualifiers + 1))
        if combos > 20000:
            return True
    return False


@lru_cache(maxsize=8192)
def _native_product_key_cached(product: str) -> str:
    """Canonical native-product key for a self-reported product
    string, or "" when it is not one of the five native products.
    Fail-closed on spelling variants: compact-form match
    (longest alias first, so "Grok( Bot" keys grok-bot, not
    grok) plus spaced exact match, both after the Dart
    closure fold. Cached: list/invoke paths re-check the
    same product strings repeatedly (C4)."""
    if _needs_dp_matcher(product):
        forms = _dp_alias_forms(product)
    else:
        forms = {form for form in _compact_forms(product)
                 if form in _COMPACT_TO_KEY}
    matches = [
        (len(form), form, _COMPACT_TO_KEY[form]) for form in forms
    ]
    if matches:
        return max(matches)[2]
    return _ALIAS_TO_KEY.get(_normalize(product), "")


def native_product_key(product) -> str:
    if not isinstance(product, str):
        return ""
    return _native_product_key_cached(product)


def is_native_product(product) -> bool:
    return bool(native_product_key(product))


def native_label(product) -> str:
    key = native_product_key(product)
    return NATIVE_PRODUCTS[key][0] if key else ""


def hub_can_wake(product) -> bool:
    key = native_product_key(product)
    return bool(key and NATIVE_PRODUCTS[key][2])


def handshake(tenant_id: str, agent_id: str, product) -> dict:
    """Handshake evidence for one agent, from Hub records only.

    verified: the product body has actually bound to this agent --
    an unrevoked, unexpired OAuth token (product session), a Codex
    runner thread, or a vendor runner thread. pending: a native
    product member exists but nothing has handshook yet; presenting
    it as connected would be a fake entry. not_native: ordinary
    member, this axis does not apply.

    Evidence kinds and timestamps only -- never a token value.
    """
    key = native_product_key(product)
    if not key:
        return {"state": "not_native", "product_key": "",
                "evidence": [], "last_handshake_at": None,
                "hub_can_wake": False}
    from app import storage

    now = datetime.now(timezone.utc).isoformat()
    evidence = []
    stamps = []
    with storage.connect() as conn:
        row = conn.execute(
            "SELECT MAX(COALESCE(last_used_at, created_at)) AS at "
            "FROM oauth_tokens WHERE tenant_id = ? AND agent_id = ? "
            "AND revoked_at IS NULL AND expires_at > ?",
            (tenant_id, agent_id, now),
        ).fetchone()
        if row and row["at"]:
            evidence.append("oauth")
            stamps.append(row["at"])
        for table, kind in (("codex_threads", "codex_thread"),
                            ("vendor_threads", "vendor_thread")):
            row = conn.execute(
                f"SELECT MAX(updated_at) AS at FROM {table} "
                "WHERE tenant_id = ? AND agent_id = ?",
                (tenant_id, agent_id),
            ).fetchone()
            if row and row["at"]:
                evidence.append(kind)
                stamps.append(row["at"])
    return {
        "state": "verified" if evidence else "pending",
        "product_key": key,
        "evidence": evidence,
        "last_handshake_at": max(stamps) if stamps else None,
        "hub_can_wake": NATIVE_PRODUCTS[key][2],
    }
