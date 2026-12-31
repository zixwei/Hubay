"""Push config / webhook key / delivered event storage (storage split).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect, _now_iso,
loads_stored_json and insert_hub_event stay outside this module and are
resolved lazily through the package so monkeypatching storage.<name>
still takes effect.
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


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _fn
    return _fn(*args, **kwargs)


# --- T11 A2A push configs (per-task TaskPushNotificationConfig) ---


def insert_push_config(task_id, tenant_id, url, auth_scheme, credential_hash):
    """Insert or replace the push config registered for one task.

    credential_hash must be app.identity.keyhash.hash_key(raw_credential)
    ("sha256:<hex>"); only the hash is stored, never the raw credential.
    Returns the config dict."""
    now = _now_iso()
    with connect() as conn:
        conn.execute(
            """INSERT INTO push_configs
                   (task_id, tenant_id, url, auth_scheme, credential_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(task_id) DO UPDATE SET
                   tenant_id = excluded.tenant_id,
                   url = excluded.url,
                   auth_scheme = excluded.auth_scheme,
                   credential_hash = excluded.credential_hash,
                   created_at = excluded.created_at""",
            (task_id, tenant_id, url, auth_scheme, credential_hash, now),
        )
        conn.commit()
    return get_push_config(task_id)


def get_push_config(task_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM push_configs WHERE task_id = ?", (task_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def delete_push_config(task_id):
    """Delete the push config for a task (test reset). Returns True when one was deleted."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM push_configs WHERE task_id = ?", (task_id,)
        )
        conn.commit()
        return cur.rowcount > 0


# --- T12 JWS webhook: signing-key trust store + delivered events ---


def insert_webhook_key(kid, tenant_id, alg, public_key_jwk, valid_from, valid_until):
    """Insert a webhook signing key, status starts ACTIVE. public_key_jwk is
    a dict, stored as JSON. Returns the key dict."""
    now = _now_iso()
    with connect() as conn:
        conn.execute(
            "INSERT INTO webhook_keys "
            "(kid, tenant_id, alg, public_key_jwk, status, valid_from, valid_until, created_at) "
            "VALUES (?, ?, ?, ?, 'ACTIVE', ?, ?, ?)",
            (kid, tenant_id, alg, json.dumps(public_key_jwk), valid_from, valid_until, now),
        )
        conn.commit()
    return get_webhook_key(kid)


def get_webhook_key(kid):
    """Get a signing key by kid; None when absent. public_key_jwk is parsed back to a dict."""
    with connect() as conn:
        row = conn.execute(
            "SELECT kid, tenant_id, alg, public_key_jwk, status, valid_from, valid_until, created_at "
            "FROM webhook_keys WHERE kid = ?",
            (kid,),
        ).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["public_key_jwk"] = loads_stored_json(d["public_key_jwk"], {})
    return d


def revoke_webhook_key(kid):
    """Set a key to REVOKED (immediate, no grace). Returns True when a row moved."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE webhook_keys SET status = 'REVOKED' WHERE kid = ?",
            (kid,),
        )
        conn.commit()
        return cur.rowcount > 0


def list_webhook_keys(tenant_id):
    """All signing keys of one tenant, oldest first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT kid, tenant_id, alg, public_key_jwk, status, valid_from, valid_until, created_at "
            "FROM webhook_keys WHERE tenant_id = ? ORDER BY created_at",
            (tenant_id,),
        ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["public_key_jwk"] = loads_stored_json(d["public_key_jwk"], {})
        out.append(d)
    return out


def insert_delivered_event(event_id, task_id, tenant_id):
    """First insert returns True; an existing event_id returns False
    (INSERT OR IGNORE + rowcount), so a concurrent replay is a duplicate."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO delivered_events "
            "(event_id, task_id, tenant_id, delivered_at) VALUES (?, ?, ?, ?)",
            (event_id, task_id, tenant_id, _now_iso()),
        )
        if cur.rowcount > 0:
            # #yrqyzz: task.webhook_received, same transaction, only on
            # first acceptance (legacy issue 2; Gap C resolved -- this is
            # the real 3-param insert_delivered_event, confirmed the only
            # definition and only call site). Metadata only: event_id,
            # task_id, accepted_at -- no JWS payload, no body, no key
            # material (design §1.3).
            from app.messaging import build_envelope

            webhook_envelope = build_envelope(
                tenant_id=tenant_id,
                sender_agent_id="console",
                recipient_agent_id="console",
                task_id=task_id,
                event_type="task.webhook_received",
                payload={
                    "event_id": event_id,
                    "task_id": task_id,
                    "accepted_at": _now_iso(),
                },
            )
            insert_hub_event(
                conn, tenant_id=tenant_id, task_id=task_id,
                event_type="task.webhook_received", envelope=webhook_envelope,
            )
        conn.commit()
        return cur.rowcount > 0


def get_delivered_event(event_id):
    """Get a delivery record by event_id; None when absent."""
    with connect() as conn:
        row = conn.execute(
            "SELECT event_id, task_id, tenant_id, delivered_at "
            "FROM delivered_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
    return dict(row) if row is not None else None
