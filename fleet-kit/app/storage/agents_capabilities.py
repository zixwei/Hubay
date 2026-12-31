"""Agent + capabilities storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. External names
(connect, insert_hub_event, now_iso) stay in / are re-exported by the package
__init__ and are resolved lazily so monkeypatching storage.<name>
still takes effect.
"""
import json


def connect(*args, **kwargs):
    from app.storage import connect as _impl
    return _impl(*args, **kwargs)


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _impl
    return _impl(*args, **kwargs)


def now_iso(*args, **kwargs):
    from app.storage import now_iso as _impl
    return _impl(*args, **kwargs)


def _replace_capabilities_in_txn(conn, tenant_id, agent_id, entries, now):
    """Replace one agent's capability_table rows and mirror the
    primary/secondary names into agents.capabilities, same txn.
    entries: [(capability, level, note)]."""
    conn.execute(
        "DELETE FROM capability_table WHERE tenant_id = ? AND agent_id = ?",
        (tenant_id, agent_id))
    for capability, level, note in entries:
        conn.execute(
            "INSERT INTO capability_table (tenant_id, agent_id, "
            "capability, level, note, updated_at) VALUES (?,?,?,?,?,?)",
            (tenant_id, agent_id, capability, level, note, now))
    names = [c for c, level, _ in entries if level != "excluded"]
    conn.execute(
        "UPDATE agents SET capabilities = ? "
        "WHERE agent_id = ? AND tenant_id = ?",
        (json.dumps(names, ensure_ascii=False), agent_id, tenant_id))
    return names


def replace_capabilities(tenant_id, agent_id, entries, now):
    with connect() as conn:
        names = _replace_capabilities_in_txn(
            conn, tenant_id, agent_id, entries, now)
        conn.commit()
        return names


def capability_rows(tenant_id, agent_id=None):
    sql = ("SELECT * FROM capability_table WHERE tenant_id = ?")
    params = [tenant_id]
    if agent_id is not None:
        sql += " AND agent_id = ?"
        params.append(agent_id)
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def capability_names_map(tenant_id):
    """agent_id -> [capability names] from the sole source, primary
    first then secondary; excluded never listed as a capability."""
    order = {"primary": 0, "secondary": 1}
    grouped = {}
    for row in capability_rows(tenant_id):
        if row["level"] == "excluded":
            continue
        grouped.setdefault(row["agent_id"], []).append(row)
    return {
        agent_id: [r["capability"] for r in sorted(
            rows, key=lambda r: (order.get(r["level"], 9),
                                 r["capability"].casefold()))]
        for agent_id, rows in grouped.items()
    }


def insert_agent(agent_id, tenant_id, name, endpoint, capabilities, status, created_at):
    with connect() as conn:
        conn.execute(
            "INSERT INTO agents (agent_id, tenant_id, name, endpoint, capabilities, status, created_at) VALUES (?,?,?,?,?,?,?)",
            (agent_id, tenant_id, name, endpoint, json.dumps(capabilities), status, created_at),
        )
        _replace_capabilities_in_txn(
            conn, tenant_id, agent_id,
            [(str(c).strip(), "secondary", "") for c in capabilities
             if str(c).strip()],
            created_at)
        conn.commit()


def get_agent(agent_id, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            row = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ?", (agent_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ? AND tenant_id = ?",
                (agent_id, tenant_id),
            ).fetchone()
    return dict(row) if row else None


_AGENT_ORDER = ("ORDER BY (sort_order IS NULL), sort_order, "
                "created_at, agent_id")


def list_agents(tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            rows = conn.execute(
                f"SELECT * FROM agents {_AGENT_ORDER}").fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM agents WHERE tenant_id = ? {_AGENT_ORDER}",
                (tenant_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def set_agent_order(tenant_id, agent_ids):
    """Persist the owner's member order (#yta086): listed agents get
    sort_order 0..n-1 in the given sequence, in one transaction, with an
    agent.reordered hub event so other clients refresh. Agents not listed
    keep their previous sort_order. Returns the tenant's full ordered id
    list, or None when any listed id is not an agent of this tenant
    (nothing is written then -- a stale/foreign id must not half-apply)."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        known = {r[0] for r in conn.execute(
            "SELECT agent_id FROM agents WHERE tenant_id = ?",
            (tenant_id,)).fetchall()}
        if any(a not in known for a in agent_ids):
            return None
        for i, agent_id in enumerate(agent_ids):
            conn.execute(
                "UPDATE agents SET sort_order = ? "
                "WHERE agent_id = ? AND tenant_id = ?",
                (i, agent_id, tenant_id))
        from app.messaging import build_envelope

        envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id="console",
            recipient_agent_id="console",
            task_id="agents-order",
            event_type="agent.reordered",
            payload={"agent_ids": list(agent_ids)},
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id="agents-order",
            event_type="agent.reordered", envelope=envelope,
        )
        conn.commit()
    return [r["agent_id"] for r in list_agents(tenant_id=tenant_id)]


def _revoke_unused_connect_codes(conn, tenant_id, agent_id, revoked_at):
    """Revoke every unspent reconnect code inside the caller's transaction."""
    cur = conn.execute(
        "UPDATE connect_codes SET revoked_at=? WHERE tenant_id=? AND agent_id=?"
        " AND used_at IS NULL AND revoked_at IS NULL",
        (revoked_at, tenant_id, agent_id),
    )
    return cur.rowcount


def set_agent_status(agent_id, status, tenant_id=None):
    """Set an agent's status, emitting agent.status.changed in the same
    transaction when it actually changes.

    The status change is a CAS (Codex P2, PR #49 round 3): the UPDATE
    is conditional on the status read at the top of the attempt, and a
    lost race (rowcount 0) retries in a fresh transaction, up to 3
    attempts. Without this, overlapping approve/suspend calls could
    both read the same `from` status before either wrote, so the later
    event reported a stale `from` -- or emitted no event at all when
    the stale read already equalled the requested status, even though
    it overwrote the other request's state. With the retry, every
    emitted event reflects the transition actually committed.
    Returns True when the agent ends in `status` (including an idempotent
    no-op re-approve), False only when the agent does not exist in the
    tenant (or contention never settles within 3 attempts)."""
    for _attempt in range(3):
        with connect() as conn:
            # Read the pre-change status inside this same block so
            # "from" is exact and so a no-op call (status unchanged) can
            # be detected before deciding whether to emit anything.
            if tenant_id is None:
                before_row = conn.execute(
                    "SELECT status, tenant_id FROM agents WHERE agent_id = ?", (agent_id,)
                ).fetchone()
            else:
                before_row = conn.execute(
                    "SELECT status, tenant_id FROM agents WHERE agent_id = ? AND tenant_id = ?",
                    (agent_id, tenant_id),
                ).fetchone()
            if before_row is None:
                return False
            from_status = before_row["status"]
            if from_status == status:
                if status == "Suspended":
                    _revoke_unused_connect_codes(
                        conn, tenant_id or before_row["tenant_id"], agent_id,
                        now_iso(),
                    )
                    conn.commit()
                return True
            if tenant_id is None:
                cur = conn.execute(
                    "UPDATE agents SET status = ? WHERE agent_id = ? AND status = ?",
                    (status, agent_id, from_status),
                )
            else:
                cur = conn.execute(
                    "UPDATE agents SET status = ? WHERE agent_id = ? AND tenant_id = ? AND status = ?",
                    (status, agent_id, tenant_id, from_status),
                )
            if cur.rowcount == 0:
                # Another writer changed the status between our read and
                # our update: retry with a fresh read (new transaction).
                continue
            # agent.status.changed, same transaction, and only when the
            # status actually changed -- a no-op call (e.g. a seed
            # re-run or a repeated approve on an already-Active agent)
            # must not fabricate a from==to event.
            from app.messaging import build_envelope

            event_tenant_id = tenant_id or before_row["tenant_id"]
            if status == "Suspended":
                _revoke_unused_connect_codes(
                    conn, event_tenant_id, agent_id, now_iso())
            agent_envelope = build_envelope(
                tenant_id=event_tenant_id,
                sender_agent_id="console",
                recipient_agent_id="console",
                task_id=agent_id,
                event_type="agent.status.changed",
                payload={"agent_id": agent_id, "from": from_status, "to": status},
            )
            insert_hub_event(
                conn, tenant_id=event_tenant_id, task_id=agent_id,
                event_type="agent.status.changed", envelope=agent_envelope,
            )
            conn.commit()
            return True
    return False


def update_agent_profile(agent_id, tenant_id, name, role, capabilities=None,
                         can_dispatch=None):
    """Owner edits a member's display name / duty. agent_id and product
    never change here, so the agent's key and connection stay valid.
    Emits agent.updated in the same transaction when something actually
    changes. Returns False only when the agent is not in the tenant."""
    with connect() as conn:
        before = conn.execute(
            "SELECT name, role, capabilities, can_dispatch FROM agents WHERE agent_id = ? AND tenant_id = ?",
            (agent_id, tenant_id),
        ).fetchone()
        if before is None:
            return False
        import json as _json
        new_caps = (before["capabilities"] if capabilities is None
                    else _json.dumps(capabilities, ensure_ascii=False))
        new_can_dispatch = (
            before["can_dispatch"] if can_dispatch is None
            else (1 if can_dispatch else 0))
        if (before["name"] == name and before["role"] == role
                and before["capabilities"] == new_caps
                and before["can_dispatch"] == new_can_dispatch):
            return True
        conn.execute(
            "UPDATE agents SET name = ?, role = ?, capabilities = ?,"
            " can_dispatch = ?"
            " WHERE agent_id = ? AND tenant_id = ?",
            (name, role, new_caps, new_can_dispatch, agent_id, tenant_id),
        )
        if capabilities is not None:
            # Sole source: PATCH writes the table; the column above is
            # only its mirror (same transaction). Preserve owner
            # level/note by name and keep excluded rows the name list
            # does not mention -- the edit dialog always sends the
            # visible names, and a rename must not wipe metadata.
            from app.messaging import now_iso as _now_iso
            prior = {
                r["capability"]: (r["level"], r["note"])
                for r in conn.execute(
                    "SELECT capability, level, note FROM capability_table "
                    "WHERE tenant_id = ? AND agent_id = ?",
                    (tenant_id, agent_id)).fetchall()}
            entries = [(c, *prior.get(c, ("secondary", "")))
                       for c in capabilities]
            entries += [(c, level, note)
                        for c, (level, note) in prior.items()
                        if level == "excluded" and c not in capabilities]
            _replace_capabilities_in_txn(
                conn, tenant_id, agent_id, entries, _now_iso())
        from app.messaging import build_envelope

        envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id="console",
            recipient_agent_id="console",
            task_id=agent_id,
            event_type="agent.updated",
            payload={"agent_id": agent_id, "name": name, "role": role,
                         "capabilities": _json.loads(new_caps),
                         "can_dispatch": bool(new_can_dispatch)},
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id=agent_id,
            event_type="agent.updated", envelope=envelope,
        )
        conn.commit()
        return True
