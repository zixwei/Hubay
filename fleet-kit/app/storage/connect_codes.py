"""Tunnel connect codes + issued agent keys storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. Package-level helpers
(connect, insert_hub_event, _replace_capabilities_in_txn,
_revoke_unused_connect_codes, _sub_parse_ts, loads_stored_json,
clean_surrogates) stay in the package __init__ and are resolved lazily
so monkeypatching storage.<name> still takes effect.
"""
import hashlib
import json
import uuid


def connect():
    from app.storage import connect as _connect
    return _connect()


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _fn
    return _fn(*args, **kwargs)


def _replace_capabilities_in_txn(*args, **kwargs):
    from app.storage import _replace_capabilities_in_txn as _fn
    return _fn(*args, **kwargs)


def _revoke_unused_connect_codes(*args, **kwargs):
    from app.storage import _revoke_unused_connect_codes as _fn
    return _fn(*args, **kwargs)


def _sub_parse_ts(*args, **kwargs):
    from app.storage import _sub_parse_ts as _fn
    return _fn(*args, **kwargs)


def loads_stored_json(*args, **kwargs):
    from app.storage import loads_stored_json as _fn
    return _fn(*args, **kwargs)


def clean_surrogates(*args, **kwargs):
    from app.storage import clean_surrogates as _fn
    return _fn(*args, **kwargs)


# --- Tunnel connect codes + issued agent keys (docs/tunnel-connect.md) ---

def create_connect_code(code_hash, tenant_id, agent_id, name, vendor,
                        capabilities, expires_at, created_at, scopes=None):
    with connect() as conn:
        conn.execute(
            "INSERT INTO connect_codes (code_hash, tenant_id, agent_id, name,"
            " vendor, capabilities, scopes, expires_at, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (code_hash, tenant_id, agent_id, name, vendor,
             json.dumps(capabilities),
             json.dumps(sorted(scopes)) if scopes is not None else None,
             expires_at, created_at),
        )
        conn.commit()


def find_issued_agent_key(key_hashes):
    """Live issued key row for any presented hash form, else None."""
    if not key_hashes:
        return None
    marks = ",".join("?" for _ in key_hashes)
    with connect() as conn:
        row = conn.execute(
            f"SELECT tenant_id, agent_id, scopes FROM issued_agent_keys"
            f" WHERE key_hash IN ({marks}) AND revoked_at IS NULL",
            list(key_hashes),
        ).fetchone()
    return dict(row) if row else None


def has_issued_agent_key(tenant_id, agent_id) -> bool:
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM issued_agent_keys WHERE tenant_id=? AND agent_id=?"
            " AND revoked_at IS NULL LIMIT 1",
            (tenant_id, agent_id),
        ).fetchone()
    return row is not None


def record_dispatch_log(tenant_id, creator_agent_id, assignee_agent_id,
                        kind, ref_id, created_at):
    with connect() as conn:
        conn.execute(
            "INSERT INTO agent_dispatch_log (tenant_id, creator_agent_id,"
            " assignee_agent_id, kind, ref_id, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (tenant_id, creator_agent_id, assignee_agent_id or "", kind,
             ref_id or "", created_at))
        conn.commit()


def count_recent_dispatches(tenant_id, creator_agent_id, since_iso) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM agent_dispatch_log"
            " WHERE tenant_id = ? AND creator_agent_id = ?"
            " AND created_at >= ?",
            (tenant_id, creator_agent_id, since_iso)).fetchone()
    return int(row["n"]) if row else 0
def register_nexus_proof(tenant_id, record, source_agent_id, registered_at):
    """Insert one proof registration; same (tenant, proof_hash) returns
    the existing row with stored=False (idempotent)."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO nexus_proof_records (tenant_id,"
            " proof_hash, recorded_at, endpoint_host, status_code,"
            " latency_ms, response_sha256, model, proof_size_bytes,"
            " source_agent_id, registered_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tenant_id, record["proof_hash"], record["recorded_at"],
             record.get("endpoint_host", ""), record.get("status_code"),
             record.get("latency_ms"), record.get("response_sha256", ""),
             record.get("model", ""), record.get("proof_size_bytes"),
             source_agent_id, registered_at))
        stored = cur.rowcount > 0
        row = conn.execute(
            "SELECT * FROM nexus_proof_records"
            " WHERE tenant_id=? AND proof_hash=?",
            (tenant_id, record["proof_hash"])).fetchone()
        conn.commit()
    return dict(row), stored


def latest_nexus_proof(tenant_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM nexus_proof_records WHERE tenant_id=?"
            " ORDER BY registered_at DESC, proof_hash DESC LIMIT 1",
            (tenant_id,)).fetchone()
    return dict(row) if row else None
def disconnect_agent(tenant_id, agent_id, now_iso):
    """#jwwcpv: owner disconnects a connected agent, atomically.

    Revokes every issued agent key, suspends the member (so env-key
    credentials are refused too -- identity requires Active), clears
    last_seen (presence offline immediately), marks runners offline and
    stamps disconnected_at. Returns {previous_status, revoked_keys} or
    None when the agent is not in this tenant. Outstanding unspent
    connect codes are revoked in this transaction. Re-activation requires
    the owner's normal approval path before a fresh code can reconnect."""
    with connect() as conn:
        row = conn.execute(
            "SELECT status FROM agents WHERE agent_id=? AND tenant_id=?",
            (agent_id, tenant_id)).fetchone()
        if row is None:
            return None
        previous = row["status"]
        cur = conn.execute(
            "UPDATE issued_agent_keys SET revoked_at=? WHERE tenant_id=?"
            " AND agent_id=? AND revoked_at IS NULL",
            (now_iso, tenant_id, agent_id))
        revoked = cur.rowcount
        conn.execute(
            "UPDATE agents SET status='Suspended', last_seen_at=NULL,"
            " disconnected_at=? WHERE agent_id=? AND tenant_id=?",
            (now_iso, agent_id, tenant_id))
        _revoke_unused_connect_codes(conn, tenant_id, agent_id, now_iso)
        conn.execute(
            "UPDATE agent_runners SET status='offline', is_active=0,"
            " updated_at=? WHERE tenant_id=? AND agent_id=?",
            (now_iso, tenant_id, agent_id))
        if previous != "Suspended":
            from app.messaging import build_envelope
            envelope = build_envelope(
                tenant_id=tenant_id, sender_agent_id="console",
                recipient_agent_id="console", task_id=agent_id,
                event_type="agent.status.changed",
                payload={"agent_id": agent_id, "from": previous,
                         "to": "Suspended", "reason": "disconnected"})
            insert_hub_event(
                conn, tenant_id=tenant_id, task_id=agent_id,
                event_type="agent.status.changed", envelope=envelope)
        conn.commit()
    return {"previous_status": previous, "revoked_keys": revoked}



def delete_agent(tenant_id, agent_id, now_iso):
    """Hard-delete a member profile (tenant-admin action).

    One transaction: revoke issued keys + unspent connect codes,
    drop runners and secret grants for the agent, then delete the
    agents row. History (tasks/messages/audit) keeps the agent_id
    string; nothing else is purged. Returns {previous_status,
    revoked_keys} or None when the agent is not in this tenant.
    Refusing self-delete / admin-scope targets is the router's job
    (it knows the acting principal and live scopes)."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM agents WHERE agent_id=? AND tenant_id=?",
            (agent_id, tenant_id)).fetchone()
        if row is None:
            conn.rollback()
            return None
        previous = row["status"]
        cur = conn.execute(
            "UPDATE issued_agent_keys SET revoked_at=? WHERE tenant_id=?"
            " AND agent_id=? AND revoked_at IS NULL",
            (now_iso, tenant_id, agent_id))
        revoked = cur.rowcount
        _revoke_unused_connect_codes(conn, tenant_id, agent_id, now_iso)
        for table in ("agent_runners", "secret_grants"):
            conn.execute(
                f"DELETE FROM {table} WHERE tenant_id=?"
                " AND agent_id=?", (tenant_id, agent_id))
        conn.execute(
            "DELETE FROM agents WHERE agent_id=? AND tenant_id=?",
            (agent_id, tenant_id))
        conn.commit()
    return {"previous_status": previous, "revoked_keys": revoked}



def cancel_pending_connection(tenant_id, agent_id, now_iso, decided_by):
    """#j7xnag: cancel a mid-connection (Pending) member atomically.

    Only Pending is cancellable; Unconnected is the idempotent result of
    an earlier cancel and still clears any code/approval issued since.
    Active/Suspended return ``not_connecting`` untouched, so this can
    never become a back-door disconnect/delete for a connected member.

    In one transaction: revoke unspent connect codes and issued keys,
    deny pending/needs-info ``agent.admit`` approvals (with the same
    approval.decided events as a normal decision), consume granted but
    unused ``agent.admit`` confirmations, mark runners offline, and
    reset the retained profile to Unconnected. A fresh owner-issued
    code may reconnect that profile; every pre-cancel code stays
    revoked. Returns (outcome, counts-or-None), outcome in
    {ok, already_unconnected, not_connecting, not_found}.
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM agents WHERE agent_id=? AND tenant_id=?",
            (agent_id, tenant_id)).fetchone()
        if row is None:
            conn.rollback()
            return "not_found", None
        previous = row["status"]
        if previous not in ("Pending", "Unconnected"):
            conn.rollback()
            return "not_connecting", {"previous_status": previous}

        revoked_codes = _revoke_unused_connect_codes(
            conn, tenant_id, agent_id, now_iso)
        cur = conn.execute(
            "UPDATE issued_agent_keys SET revoked_at=? WHERE tenant_id=?"
            " AND agent_id=? AND revoked_at IS NULL",
            (now_iso, tenant_id, agent_id))
        revoked_keys = cur.rowcount

        pending_rows = conn.execute(
            "UPDATE approvals SET status='denied', decided_by=?,"
            " decided_at=?, decision_reason='connection_cancelled',"
            " updated_at=? WHERE tenant_id=? AND operation='agent.admit'"
            " AND target=? AND status IN ('pending','needs_info')"
            " RETURNING approval_id, operation, target, requested_by, reason",
            (decided_by, now_iso, now_iso, tenant_id, agent_id)).fetchall()
        if pending_rows:
            from app.messaging import build_envelope
            for approval in pending_rows:
                envelope = build_envelope(
                    tenant_id=tenant_id,
                    sender_agent_id=decided_by,
                    recipient_agent_id="console",
                    task_id=approval["approval_id"],
                    event_type="approval.decided",
                    payload={
                        "approval_id": approval["approval_id"],
                        "decision": "denied",
                        "reason": approval["reason"],
                        "decided_by": decided_by,
                    },
                )
                insert_hub_event(
                    conn, tenant_id=tenant_id,
                    task_id=approval["approval_id"],
                    event_type="approval.decided", envelope=envelope)
        cur = conn.execute(
            "UPDATE approvals SET used=1 WHERE tenant_id=?"
            " AND operation='agent.admit' AND target=?"
            " AND status='granted' AND used=0",
            (tenant_id, agent_id))
        consumed_confirmations = cur.rowcount

        conn.execute(
            "UPDATE agents SET status='Unconnected', last_seen_at=NULL,"
            " disconnected_at=? WHERE agent_id=? AND tenant_id=?",
            (now_iso, agent_id, tenant_id))
        conn.execute(
            "UPDATE agent_runners SET status='offline', is_active=0,"
            " updated_at=? WHERE tenant_id=? AND agent_id=?",
            (now_iso, tenant_id, agent_id))
        if previous != "Unconnected":
            from app.messaging import build_envelope
            envelope = build_envelope(
                tenant_id=tenant_id, sender_agent_id="console",
                recipient_agent_id="console", task_id=agent_id,
                event_type="agent.status.changed",
                payload={"agent_id": agent_id, "from": previous,
                         "to": "Unconnected",
                         "reason": "connection_cancelled"})
            insert_hub_event(
                conn, tenant_id=tenant_id, task_id=agent_id,
                event_type="agent.status.changed", envelope=envelope)
        conn.commit()
    outcome = "already_unconnected" if previous == "Unconnected" else "ok"
    return outcome, {
        "previous_status": previous,
        "revoked_codes": revoked_codes,
        "revoked_keys": revoked_keys,
        "denied_approvals": len(pending_rows),
        "consumed_confirmations": consumed_confirmations,
    }


def revoke_issued_agent_keys(tenant_id, agent_id, revoked_at) -> int:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE issued_agent_keys SET revoked_at=? WHERE tenant_id=?"
            " AND agent_id=? AND revoked_at IS NULL",
            (revoked_at, tenant_id, agent_id),
        )
        _revoke_unused_connect_codes(conn, tenant_id, agent_id, revoked_at)
        conn.commit()
        return cur.rowcount


def redeem_connect_code(code_hash, agent_key_hash, now_iso, now_dt,
                        display_name="", product=""):
    """Atomically spend a connect code and issue the agent key.

    Returns (outcome, row): outcome is 'ok', 'invalid' (unknown, used or
    expired or revoked -- deliberately indistinguishable),
    'agent_conflict', or 'invalid_name' (unsafe or reserved
    self-reported name/product). Neither conflict nor invalid_name
    spends the code: the holder may retry before expiry with a different
    self-reported name. A non-Active owner-prefilled agent returns the
    same invalid outcome and its remaining codes are revoked; reconnect
    is not an implicit re-approval.

    On 'ok' a new agent is Active: the owner issuing its code is the
    owner confirmation, so the card/subscription/approval admission
    chain is replaced by a clearly labelled self-owned subscription row
    when none is in force (docs/tunnel-connect.md).

    Reconnect semantics: only an owner-prefilled agent_id (the code row
    carries one) may touch an existing same-tenant Active agent -- update
    its name/product and revoke its previously issued keys in the same
    transaction (key rotation). A non-Active existing agent must first
    pass the normal owner approval path and then receive a fresh code. A self-derived id
    (owner left agent_id blank, id slugified from the self-reported
    name) that collides with ANY existing agent, same tenant or not,
    is rejected as 'agent_conflict' and never updates, revives, or
    rotates that agent: the code holder must not choose whose identity
    to take over by self-reporting their name.
    """
    import hashlib
    from datetime import timedelta

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM connect_codes WHERE code_hash=?", (code_hash,)
        ).fetchone()
        if (row is None or row["used_at"] is not None
                or row["revoked_at"] is not None):
            conn.rollback()
            return "invalid", None
        expires = _sub_parse_ts(row["expires_at"])
        if expires is None or expires < now_dt:
            conn.rollback()
            return "invalid", None
        tenant_id, agent_id = row["tenant_id"], row["agent_id"]
        # Name resolution: the owner's prefilled name wins, then the
        # agent's self-reported display_name, then an auto label. When
        # the owner left the name blank the code carries no agent_id
        # either; derive it from the self-reported name (slug), or an
        # auto-numbered id when the agent reports nothing.
        self_name = (display_name or "").strip()[:128]
        raw_product = (product or "").strip()[:64]
        self_product = raw_product or row["vendor"]
        # Self-reported strings land in the member list, logs and the
        # connect script's output: reject C0/C1 controls, bidi overrides
        # and zero-width characters instead of storing them verbatim.
        def _unsafe(s):
            return any(
                ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F
                or ord(c) in (0x00AD, 0x061C, 0x2060, 0xFEFF)
                or 0x200B <= ord(c) <= 0x200F
                or 0x202A <= ord(c) <= 0x202E
                or 0x2066 <= ord(c) <= 0x2069
                for c in s
            )
        if _unsafe(self_name) or _unsafe(raw_product):
            conn.rollback()
            return "invalid_name", None
        name = row["name"] or self_name
        self_derived = False
        import re as _re
        slug = _re.sub(r"[^a-z0-9._-]+", "-", self_name.lower()).strip("-._")
        slug = slug[:64].strip("-._")
        # Reserved: system actors + principal tokens (user/owner/lead/
        # sweeper, octopus.fleet.constants.RESERVED_AGENT_IDS; F1).
        reserved_ids = ("console", "orchestrator", "worker",
                        "user", "owner", "lead", "sweeper")
        if agent_id and agent_id.strip().lower() in reserved_ids:
            # Owner-prefilled reserved id (legacy code row): refuse
            # without spending the code.
            conn.rollback()
            return "invalid_name", None
        if self_name and not row["name"] and slug in reserved_ids:
            # Reserved system role: a self-reported display name must
            # not claim it, whether or not the owner prefilled an
            # agent_id (owner-prefilled name wins and is unaffected).
            conn.rollback()
            return "invalid_name", None
        if not agent_id:
            if slug and slug not in reserved_ids:
                agent_id = slug
                self_derived = True
            else:
                n = conn.execute(
                    "SELECT COUNT(*) AS c FROM agents WHERE tenant_id=?",
                    (tenant_id,),
                ).fetchone()["c"]
                agent_id = f"agent-{n + 1}"
                while conn.execute(
                    "SELECT 1 FROM agents WHERE agent_id=?", (agent_id,)
                ).fetchone():
                    n += 1
                    agent_id = f"agent-{n + 1}"
            if not name:
                name = agent_id
        existing = conn.execute(
            "SELECT tenant_id, status, name FROM agents WHERE agent_id=?",
            (agent_id,),
        ).fetchone()
        if (existing is not None and not self_derived
                and existing["tenant_id"] == tenant_id
                and existing["status"] not in ("Active", "Unconnected")):
            # A connect code is not an owner re-approval. Consume its
            # validity without revealing whether the prefilled member is
            # Pending/Suspended; a fresh owner approval and a new code are
            # required before such a member can reconnect. Unconnected
            # (owner-cancelled Pending) is handled above and may use a
            # fresh owner-issued code directly.
            _revoke_unused_connect_codes(conn, tenant_id, agent_id, now_iso)
            conn.commit()
            return "invalid", None
        if existing is not None and (self_derived
                                     or existing["tenant_id"] != tenant_id):
            # Self-derived collision (any tenant, any status incl.
            # Suspended): reject without spending the code and without
            # touching the existing row or its keys. Suffixing was
            # rejected as a design: it mints a second member displaying
            # the same name, which the owner cannot tell apart. To
            # reconnect an existing agent the owner prefills its
            # agent_id when issuing the code. Owner-prefilled id owned
            # by another tenant conflicts the same way.
            conn.rollback()
            return "agent_conflict", None
        if self_name and not row["name"]:
            # Same-tenant display-name claim: a self-reported name must
            # not duplicate another member's display name, whether the
            # code is blank or carries an owner-prefilled agent_id
            # (reconnecting that same agent under its own name is fine).
            dupe = conn.execute(
                "SELECT 1 FROM agents WHERE tenant_id=?"
                " AND lower(name)=lower(?) AND agent_id<>?",
                (tenant_id, self_name, agent_id),
            ).fetchone()
            if dupe is not None:
                conn.rollback()
                return "agent_conflict", None
        conn.execute(
            "UPDATE connect_codes SET used_at=? WHERE code_hash=? AND used_at IS NULL",
            (now_iso, code_hash),
        )
        if existing is None:
            conn.execute(
                "INSERT INTO agents (agent_id, tenant_id, name, endpoint,"
                " capabilities, status, created_at, product)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (agent_id, tenant_id, name, "remote-agent",
                 row["capabilities"], "Active", now_iso, self_product),
            )
            _caps = loads_stored_json(row["capabilities"], [], str)
            _replace_capabilities_in_txn(
                conn, tenant_id, agent_id,
                [(str(c).strip(), "secondary", "")
                 for c in _caps if str(c).strip()],
                now_iso)
        else:
            conn.execute(
                "UPDATE agents SET name=?, product=?, status='Active',"
                " disconnected_at=NULL"
                " WHERE agent_id=?",
                (name, self_product, agent_id),
            )
        # Subscription alignment: keep an in-force valid row; otherwise
        # record the owner-issued self-owned row so admission-derived
        # views (subscription_status, assignment gates) stay consistent.
        valid = conn.execute(
            "SELECT subscription_id, expires_at FROM subscriptions"
            " WHERE tenant_id=? AND agent_id=? AND status='valid'",
            (tenant_id, agent_id),
        ).fetchone()
        valid_in_force = valid is not None and (
            (_sub_parse_ts(valid["expires_at"]) or now_dt) >= now_dt
        )
        if not valid_in_force:
            if valid is not None:
                conn.execute(
                    "UPDATE subscriptions SET status='expired'"
                    " WHERE subscription_id=?",
                    (valid["subscription_id"],),
                )
            ref = hashlib.sha256(clean_surrogates(
                f"{tenant_id}:{agent_id}:connect-code").encode()
            ).hexdigest()
            # A released/expired row may already hold this ref; the unique
            # index only covers status='valid', so reuse is safe unless
            # another agent holds it valid (cannot: ref is per agent).
            conn.execute(
                "INSERT INTO subscriptions (subscription_id, tenant_id,"
                " agent_id, vendor, plan_label, account_ref_hash, reference,"
                " status, verified_by, verified_at, expires_at, created_at,"
                " notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), tenant_id, agent_id,
                 self_product or "self", "自有 agent (连接码)", ref, "",
                 "valid", "owner-connect-code", now_iso,
                 (now_dt + timedelta(days=3650)).isoformat(), now_iso,
                 "owner issued a one-time connect code"),
            )
        conn.execute(
            "UPDATE issued_agent_keys SET revoked_at=? WHERE tenant_id=?"
            " AND agent_id=? AND revoked_at IS NULL",
            (now_iso, tenant_id, agent_id),
        )
        conn.execute(
            "INSERT INTO issued_agent_keys (key_hash, tenant_id, agent_id,"
            " scopes, created_at) VALUES (?,?,?,?,?)",
            (agent_key_hash, tenant_id, agent_id,
             row["scopes"] if "scopes" in row.keys() else None, now_iso),
        )
        conn.commit()
        return "ok", {"tenant_id": tenant_id, "agent_id": agent_id,
                      "name": name, "vendor": self_product,
                      "product": self_product}
