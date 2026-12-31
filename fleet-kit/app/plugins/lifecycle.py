"""插件生命周期落库 (安装/启用/停用/卸载/更新检查, move-only 自 app/plugins.py)。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from app import storage as db
from .core import (
    PluginError,
    _SHA256,
    _SLUG,
    _TABLE,
    _TIMESTAMP,
    _now,
    _semver_key,
    loads_preserving_number_tokens,
)
from .manifest import (
    _source_checked,
    _strong_form_name,
    validate_manifest,
)


def ensure_table(conn=None) -> None:
    if conn is not None:
        conn.executescript(_TABLE)
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(plugin_installs)").fetchall()]
        if "risk_ack_sha256" not in cols:
            conn.execute(
                "ALTER TABLE plugin_installs ADD COLUMN "
                "risk_ack_sha256 TEXT NOT NULL DEFAULT ''")
        return
    with db.connect() as c:
        ensure_table(c)
        c.commit()


def _col_str(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "ignore")
    if value is None:
        return ""
    return str(value)


def _view(row) -> dict:
    """Read path re-checks every echoed column by format; a bad
    column clears and marks corrupt, the row stays recoverable /
    uninstallable (addressed by stored plugin_id, not the view)."""
    d = dict(row)
    d["enabled"] = d.get("enabled") in (1, True, "1")
    d["risk_acknowledged"] = d.get("risk_acknowledged") in (1, True, "1")
    corrupt = False
    raw = d.pop("manifest_json", "")
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8", "ignore")
    try:
        parsed = (loads_preserving_number_tokens(raw)
                  if isinstance(raw, str) else raw)
        d["manifest"] = validate_manifest(parsed)["manifest"]
    except Exception:
        d["manifest"] = {}
        corrupt = True
    for col in ("tenant_id", "plugin_id", "name", "version",
                "manifest_sha256", "risk_ack_version",
                "risk_ack_sha256", "installed_at", "updated_at",
                "source"):
        if col in d:
            d[col] = _col_str(d[col])

    def clear(col):
        nonlocal corrupt
        d[col] = ""
        corrupt = True

    # Slug shape alone is not enough: a strong-form string can
    # be slug-shaped (sk-...), so identifier columns also pass
    # the strong-form residual check or clear + corrupt.
    for col in ("plugin_id", "name"):
        if not (len(d.get(col, "")) <= 64
                and _SLUG.match(d.get(col, ""))) \
                or _strong_form_name(d.get(col, "")):
            clear(col)
    if d.get("tenant_id") and _strong_form_name(d["tenant_id"]):
        clear("tenant_id")
    try:
        _semver_key(d.get("version", ""))
    except PluginError:
        clear("version")
    if not _SHA256.match(d.get("manifest_sha256", "")):
        clear("manifest_sha256")
    if d.get("risk_ack_sha256") and not _SHA256.match(
            d["risk_ack_sha256"]):
        clear("risk_ack_sha256")
    if d.get("risk_ack_version"):
        try:
            _semver_key(d["risk_ack_version"])
        except PluginError:
            clear("risk_ack_version")
    for col in ("installed_at", "updated_at"):
        if col in d:
            stamp = d[col]
            ok_stamp = bool(_TIMESTAMP.match(stamp))
            if ok_stamp:
                try:
                    datetime.fromisoformat(
                        stamp.replace("Z", "+00:00"))
                except ValueError:
                    ok_stamp = False
            if not ok_stamp:
                clear(col)
    if d.get("risk") not in ("low", "high"):
        d["risk"] = "high"
        corrupt = True
    try:
        d["source"] = _source_checked(d.get("source", ""))
    except PluginError:
        clear("source")
    if corrupt:
        d["manifest_corrupt"] = True
    return d


def _get(conn, tenant_id: str, plugin_id: str):
    return conn.execute(
        "SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
        (tenant_id, plugin_id)).fetchone()


def install(tenant_id: str, manifest, *, acknowledge_risk: bool = False,
            allow_downgrade: bool = False, source: str = "") -> dict:
    # Install takes a manifest object only; the raw-string
    # entry is for internal re-check, a double-encoded JSON
    # string is not an installable manifest (P12).
    if not isinstance(manifest, dict):
        raise PluginError(400, "manifest must be an object")
    checked = validate_manifest(manifest)
    source = _source_checked(source)
    m = checked["manifest"]
    now = _now()
    with db.connect() as conn:
        ensure_table(conn)
        old = _get(conn, tenant_id, m["name"])
        if old is not None and allow_downgrade is not True and (
                _semver_key(m["version"])
                < _semver_key(old["version"])):
            raise PluginError(
                409, "downgrade refused; "
                     "pass allow_downgrade=true to force")
        same_package = old is not None and (
            old["manifest_sha256"] == checked["sha256"])
        ack = acknowledge_risk is True or (
            old is not None
            and old["risk_acknowledged"] in (1, True, "1")
            and old["risk_ack_version"] == m["version"]
            and old["risk_ack_sha256"] == checked["sha256"])
        if checked["risk"] == "high" and not ack:
            raise PluginError(
                403, "plugin declares hooks or local MCP command "
                     "(high risk); acknowledge_risk=true required")
        enabled = 1 if (
            old is not None
            and old["enabled"] in (1, True, "1")
            and (same_package or checked["risk"] != "high")) else 0
        conn.execute(
            "INSERT INTO plugin_installs (tenant_id, plugin_id, name,"
            " version, manifest_json, manifest_sha256, enabled, risk,"
            " risk_acknowledged, risk_ack_version, risk_ack_sha256,"
            " source, installed_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(tenant_id, plugin_id) DO UPDATE SET"
            " name=excluded.name, version=excluded.version,"
            " manifest_json=excluded.manifest_json,"
            " manifest_sha256=excluded.manifest_sha256,"
            " risk=excluded.risk,"
            " risk_acknowledged=excluded.risk_acknowledged,"
            " risk_ack_version=excluded.risk_ack_version,"
            " risk_ack_sha256=excluded.risk_ack_sha256,"
            " enabled=excluded.enabled, source=excluded.source,"
            " updated_at=excluded.updated_at",
            (tenant_id, m["name"], m["name"], m["version"],
             json.dumps(m, ensure_ascii=False, sort_keys=True),
             checked["sha256"], enabled, checked["risk"],
             1 if ack else 0, m["version"] if ack else "",
             checked["sha256"] if ack else "",
             source, now, now))
        conn.commit()
        row = _get(conn, tenant_id, m["name"])
    view = _view(row)
    view["warnings"] = checked["warnings"]
    return view


def list_plugins(tenant_id: str) -> list[dict]:
    with db.connect() as conn:
        ensure_table(conn)
        rows = conn.execute(
            "SELECT * FROM plugin_installs WHERE tenant_id=?"
            " ORDER BY plugin_id", (tenant_id,)).fetchall()
    return [_view(r) for r in rows]


def set_enabled(tenant_id: str, plugin_id: str, enabled: bool) -> dict:
    with db.connect() as conn:
        ensure_table(conn)
        cur = conn.execute(
            "UPDATE plugin_installs SET enabled=?, updated_at=?"
            " WHERE tenant_id=? AND plugin_id=?",
            (1 if enabled is True else 0, _now(), tenant_id,
             plugin_id))
        conn.commit()
        if cur.rowcount == 0:
            raise PluginError(404, "plugin not installed")
        return _view(_get(conn, tenant_id, plugin_id))


def uninstall(tenant_id: str, plugin_id: str) -> dict:
    with db.connect() as conn:
        ensure_table(conn)
        cur = conn.execute(
            "DELETE FROM plugin_installs WHERE tenant_id=?"
            " AND plugin_id=?", (tenant_id, plugin_id))
        conn.commit()
        if cur.rowcount == 0:
            raise PluginError(404, "plugin not installed")
    return {"plugin_id": plugin_id, "uninstalled": True}


def update_check(tenant_id: str, plugin_id: str,
                 latest_version: str) -> dict:
    _semver_key(latest_version)
    with db.connect() as conn:
        ensure_table(conn)
        row = _get(conn, tenant_id, plugin_id)
    if row is None:
        raise PluginError(404, "plugin not installed")
    return {
        "plugin_id": plugin_id,
        "installed_version": row["version"],
        "latest_version": latest_version,
        "update_available": _semver_key(latest_version)
        > _semver_key(row["version"]),
        "advisory": True,
    }
