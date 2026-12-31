"""Audit log row storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py (two segments: audit head /
entry reads and append / list); names re-exported there so callers/tests
using storage.<name> are unchanged. connect and loads_stored_json stay
in the package __init__ and are resolved lazily so monkeypatching
storage.connect / storage.loads_stored_json still takes effect.
"""
import json


def connect():
    from app.storage import connect as _connect
    return _connect()


def loads_stored_json(*args, **kwargs):
    from app.storage import loads_stored_json as _loads
    return _loads(*args, **kwargs)


def audit_head():
    """(seq, entry_hash) of the newest audit entry; (0, "GENESIS") when empty."""
    with connect() as conn:
        row = conn.execute(
            "SELECT seq, entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
    return (row["seq"], row["entry_hash"]) if row else (0, "GENESIS")


def _parse_audit_detail(raw):
    """Stored audit detail as a dict. The server always writes a JSON
    object; a hand-inserted invalid/non-object detail must not turn
    audit reads (tenant GET /audit included) into a 500, and its raw
    text is never echoed back (it could carry a hidden file id).
    Chain verification re-hashes the marker, so such a row simply
    fails verification instead of crashing it."""
    # Round 10 B1: the loader deep-cleans "\ud800" escapes itself;
    # chain verify then honestly fails that row instead of crashing.
    return loads_stored_json(raw, {"_unparseable_detail": True})


def get_audit_entry(seq):
    """One audit entry by seq, or None (checkpoint check in verify_chain)."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM audit_log WHERE seq = ?", (seq,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["detail"] = _parse_audit_detail(d["detail"])
    return d


def list_audit_from_seq(after_seq=0, limit=1000):
    """Oldest-first batch of entries with seq > after_seq (chain verification)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE seq > ? ORDER BY seq ASC LIMIT ?",
            (after_seq, limit),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = _parse_audit_detail(d["detail"])
        out.append(d)
    return out


def append_audit(prev_hash, entry_hash, created_at, actor, action, target, detail):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO audit_log (prev_hash, entry_hash, created_at, actor, action, target, detail) VALUES (?,?,?,?,?,?,?)",
            (prev_hash, entry_hash, created_at, actor, action, target, json.dumps(detail)),
        )
        conn.commit()
        return cur.lastrowid


def append_audit_transaction(build):
    """Append one audit entry atomically.

    build(prev_hash) returns the entry dict (entry_hash, created_at,
    actor, action, target, detail). The read of the previous hash and
    the insert run inside a single BEGIN IMMEDIATE transaction, so two
    concurrent appends can never read the same prev_hash and fork the
    chain (the race that broke verification under concurrent agent
    processes). Returns (seq, prev_hash, entry).
    """
    # Pooled borrow (#tm1ktj): same BEGIN IMMEDIATE semantics, plus
    # busy_timeout/WAL the old bare connection lacked. synchronous=FULL
    # for audit durability; pool return resets it (and isolation_level)
    # before the next borrower, or destroys the connection.
    with connect() as conn:
        conn.isolation_level = None  # manual transaction control
        conn.execute("PRAGMA synchronous = FULL")
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = row["entry_hash"] if row else "GENESIS"
            entry = build(prev_hash)
            cur = conn.execute(
                "INSERT INTO audit_log (prev_hash, entry_hash, created_at, actor, action, target, detail) VALUES (?,?,?,?,?,?,?)",
                (
                    prev_hash,
                    entry["entry_hash"],
                    entry["created_at"],
                    entry["actor"],
                    entry["action"],
                    entry["target"],
                    json.dumps(entry["detail"]),
                ),
            )
            seq = cur.lastrowid
            conn.execute("COMMIT")
            return seq, prev_hash, entry
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def last_audit_hash():
    with connect() as conn:
        row = conn.execute(
            "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
    return row["entry_hash"] if row else "GENESIS"


def _agent_audit_visibility(actor, agent_id):
    """SQL fragment + params for the project-material membership
    boundary on agent audit reads (see list_audit for the口径).
    Shared by every agent-reachable audit gather so no sibling path
    (list, per-target timeline/audit-page) can drift from it."""
    member = ("(SELECT project_id FROM project_members "
              "WHERE tenant_id = ? AND agent_id = ?)")
    # File row visible to this agent (plain or member material),
    # keyed by an id expression; placeholders in textual order:
    # tenant, then member (tenant, agent).
    def visible_row(id_expr):
        return (
            "EXISTS (SELECT 1 FROM shared_files sf"
            f" WHERE sf.file_id = {id_expr}"
            " AND sf.tenant_id = ?"
            " AND (sf.project_id IS NULL OR sf.project_id = ''"
            f" OR sf.project_id IN {member}))"
        )
    detail_path = (
        "(CASE WHEN json_valid(detail)"
        " AND json_type(detail, '$.path') = 'text'"
        " THEN json_extract(detail, '$.path') END)"
    )
    detail_method = (
        "(CASE WHEN json_valid(detail)"
        " AND json_type(detail, '$.method') = 'text'"
        " THEN json_extract(detail, '$.method') END)"
    )
    # First path segment after /files/ (the file id), or NULL.
    fid = (
        "(CASE WHEN substr(target, 1, 7) = '/files/' THEN"
        " substr(target, 8,"
        " CASE WHEN instr(substr(target, 8), '/') > 0"
        " THEN instr(substr(target, 8), '/') - 1"
        " ELSE length(substr(target, 8)) END) END)"
    )
    file_route = (
        f"(target = '/files' OR substr(target, 1, 7) = '/files/'"
        f" OR {detail_path} = '/files'"
        f" OR substr({detail_path}, 1, 7) = '/files/')"
    )
    fragment = (
        " AND CASE"
        # file.* entries
        " WHEN substr(action, 1, 5) = 'file.' THEN CASE"
        " WHEN NOT json_valid(detail) THEN 0"
        " WHEN json_type(detail, '$.project_id') = 'text'"
        " AND json_extract(detail, '$.project_id') <> '' THEN"
        f" json_extract(detail, '$.project_id') IN {member}"
        f" ELSE {visible_row('audit_log.target')} END"
        # request.denied entries
        " WHEN action = 'request.denied' THEN CASE"
        " WHEN NOT json_valid(detail) THEN 0"
        f" WHEN NOT {file_route} THEN 1"
        f" WHEN {detail_path} IS NOT NULL"
        f" AND {detail_path} <> target THEN 0"
        f" WHEN {fid} IS NULL OR {fid} = '' THEN 0"
        f" WHEN target = '/files/url' AND {detail_method} = 'POST'"
        " THEN 0"
        f" ELSE {visible_row(fid)} END"
        # request.denied.summary entries
        " WHEN action = 'request.denied.summary' THEN CASE"
        " WHEN NOT json_valid(detail) THEN 0"
        " WHEN json_type(detail, '$.route_scope') = 'text'"
        " AND json_extract(detail, '$.route_scope') = 'files'"
        " THEN 0"
        " WHEN COALESCE(json_type(detail, '$.routes'), '')"
        " <> 'object' THEN 0"
        " WHEN EXISTS (SELECT 1 FROM json_each("
        " CASE WHEN json_type(detail, '$.routes') = 'object'"
        " THEN json_extract(detail, '$.routes') ELSE '{}' END)"
        " WHERE key = '/files'"
        " OR substr(key, 1, 7) = '/files/') THEN 0"
        " ELSE 1 END"
        " ELSE 1 END"
    )
    # Placeholder order: file.* member, file.* row tenant+member,
    # denied row tenant+member.
    params = [actor, agent_id, actor, actor, agent_id,
              actor, actor, agent_id]
    return fragment, params


def list_audit_for_target(actor, target, agent_id=None):
    """All audit entries of one tenant (actor) about one target,
    oldest first.

    Agent reads (``agent_id`` given) apply the same material
    visibility filter as list_audit: gathering by target alone let
    a fleet task whose id collides with a hidden file id read that
    material's file.* rows straight out of its timeline/audit-page
    (B1-R5). Chain fields stay on the returned rows for internal
    ordering/dedupe/hash recomputation; callers serving an agent
    must strip seq/prev_hash/entry_hash (and any latest_*/broken_at
    derived from them) before responding -- timeline/audit_page
    agent_view does -- or seq gaps count hidden entries exactly."""
    sql = ("SELECT * FROM audit_log WHERE actor = ? AND target = ?")
    params = [actor, target]
    if agent_id is not None:
        fragment, frag_params = _agent_audit_visibility(actor, agent_id)
        sql += fragment
        params += frag_params
    sql += " ORDER BY seq ASC"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = _parse_audit_detail(d["detail"])
        out.append(d)
    return out


def list_audit(limit=100, actor=None, agent_id=None):
    """Newest-first audit entries, optionally scoped to one tenant
    (``actor``).

    Agent keys (``agent_id`` given, ``actor`` is its tenant) get the
    project-material membership boundary applied in the query, before
    LIMIT, on every sibling path that can name a material:

    - ``file.*`` entries: a non-empty string ``detail.project_id``
      decides by current membership; anything else (missing, null,
      empty, non-string -- shapes the server never writes for a
      material) resolves against the file row by target and fails
      closed when no visible row exists. Plain files stay visible.
    - ``request.denied`` entries on file routes (target or
      ``detail.path`` is ``/files`` or ``/files/...``): visible only
      when the file id in the path resolves to a plain file or a
      material of a project the agent currently belongs to. No file
      id (``/files``, ``POST /files/url``), a forged/deleted id, a
      target/path mismatch, or malformed detail all fail closed, so
      e.g. a member/tenant 409 on an archived material confirms
      neither its existence nor its timing to a non-member, and a
      forged-id 404 is indistinguishable (both absent).
    - ``request.denied.summary`` entries: aggregates cannot be
      attributed to one material, so file-route summaries
      (``detail.route_scope = 'files'``, written by the denial
      limiter's per-scope buckets) and legacy summaries whose
      ``detail.routes`` contains any ``/files`` route are hidden
      from agents entirely; malformed summaries fail closed.
      Non-file summaries stay visible and their counts never move
      with hidden file-route denials (separate bucket).

    Filtering after LIMIT would leak the exact count and timing of
    hidden events through short windows, so the visible set is what
    LIMIT counts. Chain fields (seq/prev_hash/entry_hash) are
    stripped for agents: seq gaps would count hidden entries just as
    precisely, and chain verification is tenant/operator work
    (/audit/verify is tenant-only). Tenant and operator reads
    (``agent_id`` None) keep the whole log with chain fields."""
    sql = "SELECT * FROM audit_log"
    params = []
    if actor is not None:
        sql += " WHERE actor = ?"
        params.append(actor)
    if agent_id is not None:
        fragment, frag_params = _agent_audit_visibility(actor, agent_id)
        sql += fragment
        params += frag_params
    sql += " ORDER BY seq DESC LIMIT ?"
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = _parse_audit_detail(d["detail"])
        if agent_id is not None:
            for field in ("seq", "prev_hash", "entry_hash"):
                d.pop(field, None)
        out.append(d)
    return out
