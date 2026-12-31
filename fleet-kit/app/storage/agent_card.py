"""Agent Card storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect, _now_iso and
loads_stored_json stay outside this module and are resolved lazily
through the package so monkeypatching storage.<name> still takes effect.
"""
import json


def connect():
    from app.storage import connect as _connect
    return _connect()


def _now_iso():
    from app.storage import _now_iso as _fn
    return _fn()


def loads_stored_json(*args, **kwargs):
    from app.storage import loads_stored_json as _fn
    return _fn(*args, **kwargs)


# --- T13 Agent Card: trust store + submitted cards -------------------------


def insert_agent_card_key(kid, tenant_id, agent_id, alg, public_key_jwk,
                          valid_from, valid_until):
    """Insert a trust-store key. status starts ACTIVE. public_key_jwk is a
    dict stored as JSON; returns the key dict."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO agent_card_keys "
            "(kid, tenant_id, agent_id, alg, public_key_jwk, status, "
            " valid_from, valid_until, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?)",
            (kid, tenant_id, agent_id, alg, json.dumps(public_key_jwk),
             valid_from, valid_until, _now_iso()),
        )
        conn.commit()
    return get_agent_card_key(kid)


def get_agent_card_key(kid):
    """Return the trust-store key dict (public_key_jwk parsed), or None."""
    with connect() as conn:
        row = conn.execute(
            "SELECT kid, tenant_id, agent_id, alg, public_key_jwk, status, "
            "valid_from, valid_until, created_at "
            "FROM agent_card_keys WHERE kid = ?",
            (kid,),
        ).fetchone()
    if row is None:
        return None
    key = dict(row)
    key["public_key_jwk"] = loads_stored_json(key["public_key_jwk"], {})
    return key


def revoke_agent_card_key(kid):
    """Set a key REVOKED; returns True when a row moved."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE agent_card_keys SET status = 'REVOKED' WHERE kid = ?",
            (kid,),
        )
        conn.commit()
        return cur.rowcount > 0


def list_agent_card_keys(tenant_id, agent_id):
    """Keys for one agent."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT kid, tenant_id, agent_id, alg, public_key_jwk, status, "
            "valid_from, valid_until, created_at "
            "FROM agent_card_keys WHERE tenant_id = ? AND agent_id = ?",
            (tenant_id, agent_id),
        ).fetchall()
    out = []
    for row in rows:
        key = dict(row)
        key["public_key_jwk"] = loads_stored_json(key["public_key_jwk"], {})
        out.append(key)
    return out


def insert_agent_card(agent_id, tenant_id, card_json, signature,
                      verification_state, reason=None):
    """Upsert a card by agent_id; card_json is a dict stored as JSON.
    verified_at is now when VERIFIED, else None. Returns the card dict."""
    now = _now_iso()
    verified_at = now if verification_state == "VERIFIED" else None
    with connect() as conn:
        conn.execute(
            "INSERT INTO agent_cards "
            "(agent_id, tenant_id, card_json, signature, verification_state, "
            " reason, verified_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(agent_id) DO UPDATE SET "
            "tenant_id = excluded.tenant_id, "
            "card_json = excluded.card_json, "
            "signature = excluded.signature, "
            "verification_state = excluded.verification_state, "
            "reason = excluded.reason, "
            "verified_at = excluded.verified_at, "
            "updated_at = excluded.updated_at",
            (agent_id, tenant_id, json.dumps(card_json), signature,
             verification_state, reason, verified_at, now, now),
        )
        conn.commit()
    return get_agent_card(agent_id)


def get_agent_card(agent_id):
    """Return the card dict (card_json parsed back to a dict), or None."""
    with connect() as conn:
        row = conn.execute(
            "SELECT agent_id, tenant_id, card_json, signature, "
            "verification_state, reason, verified_at, created_at, updated_at "
            "FROM agent_cards WHERE agent_id = ?",
            (agent_id,),
        ).fetchone()
    if row is None:
        return None
    card = dict(row)
    card["card_json"] = loads_stored_json(card["card_json"], {})
    card["card"] = card["card_json"]
    return card


def set_agent_card_state(agent_id, verification_state, reason=None):
    """Update state + reason + updated_at; returns True when a row moved."""
    now = _now_iso()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE agent_cards SET verification_state = ?, reason = ?, "
            "updated_at = ? WHERE agent_id = ?",
            (verification_state, reason, now, agent_id),
        )
        conn.commit()
        return cur.rowcount > 0
