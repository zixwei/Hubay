"""Agent wake channel storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/now_iso stay
in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect.
"""


def connect():
    from app.storage import connect as _connect
    return _connect()


def now_iso():
    from app.storage import now_iso as _now_iso
    return _now_iso()


# --- Agent wake channels (app/wake_notify.py) ---

def get_wake_channel(tenant_id, agent_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM agent_wake_channels "
            "WHERE tenant_id = ? AND agent_id = ?",
            (tenant_id, agent_id),
        ).fetchone()
    return dict(row) if row else None


def upsert_wake_channel(tenant_id, agent_id, *, email, webhook_url,
                        webhook_secret):
    with connect() as conn:
        conn.execute(
            "INSERT INTO agent_wake_channels (tenant_id, agent_id, email, "
            "webhook_url, webhook_secret, updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(tenant_id, agent_id) DO UPDATE SET "
            "email=excluded.email, webhook_url=excluded.webhook_url, "
            "webhook_secret=excluded.webhook_secret, "
            "updated_at=excluded.updated_at",
            (tenant_id, agent_id, email, webhook_url, webhook_secret,
             now_iso()),
        )
        conn.commit()
    return get_wake_channel(tenant_id, agent_id)


def record_wake_result(tenant_id, agent_id, status, error):
    """Stamp the last delivery outcome; a missing row is a no-op (the
    channel was cleared while a wake was in flight)."""
    with connect() as conn:
        conn.execute(
            "UPDATE agent_wake_channels SET last_wake_at = ?, "
            "last_status = ?, last_error = ? "
            "WHERE tenant_id = ? AND agent_id = ?",
            (now_iso(), status, error, tenant_id, agent_id),
        )
        conn.commit()
