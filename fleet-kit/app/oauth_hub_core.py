PROVIDERS = ("notion", "google", "google_workspace", "gmail",
             "youtube")
# A-class logical providers (docs/oauth-plan.md C4): the three
# Google connectors share endpoints and may share one Hub env
# client, but binding/envelope/refresh/disconnect stay separate
# so scopes never union and disconnecting one spares the others.
# Legacy "google" remains for existing bindings.
GOOGLE_FAMILY = ("google", "google_workspace", "gmail", "youtube")
_REQUIRED_SCOPE = {
    "google": {"openid"},
    "google_workspace": {
        "https://www.googleapis.com/auth/drive.readonly",
        "https://www.googleapis.com/auth/calendar.readonly"},
    "gmail": {"https://www.googleapis.com/auth/gmail.readonly"},
    "youtube": {"https://www.googleapis.com/auth/youtube.readonly"},
    # B-C4/C6 r3: Notion has no OAuth scopes (workspace-level,
    # user picks pages; token response carries no scope field).
    # Explicit empty-scope rule, not an absent rule: required
    # and ceiling are both the empty set, so a missing/empty
    # scope is the only pass and ANY granted scope at callback
    # or refresh is refused as exceeding the pinned ceiling.
    "notion": set(),
}
STATE_TTL_SECONDS = 600
PASTE_TTL_SECONDS = 24 * 3600
REFRESH_LEASE_SECONDS = 30
SWITCH_WINDOW_SECONDS = 72 * 3600
SESSION_COOKIE = "octopus_oauth_session"

_DEFAULTS = {
    "notion": {
        "auth_url": "https://api.notion.com/v1/oauth/authorize",
        "token_url": "https://api.notion.com/v1/oauth/token",
        "revoke_url": "",
        "scope": "",
    },
    "google": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "revoke_url": "https://oauth2.googleapis.com/revoke",
        "scope": "openid email",
    },
    "google_workspace": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "revoke_url": "https://oauth2.googleapis.com/revoke",
        "scope": "openid email profile "
                 "https://www.googleapis.com/auth/drive.readonly "
                 "https://www.googleapis.com/auth/calendar.readonly",
    },
    "gmail": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "revoke_url": "https://oauth2.googleapis.com/revoke",
        "scope": "openid email "
                 "https://www.googleapis.com/auth/gmail.readonly",
    },
    "youtube": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "revoke_url": "https://oauth2.googleapis.com/revoke",
        "scope": "openid email "
                 "https://www.googleapis.com/auth/youtube.readonly",
    },
}

# B-C4/C6: scope sets pinned in code; env cannot widen them.
_PINNED_SCOPE = {name: frozenset(cfg["scope"].split())
                 for name, cfg in _DEFAULTS.items()}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_states (
  state_hash TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  session_hash TEXT NOT NULL,
  provider TEXT NOT NULL,
  redirect_uri TEXT NOT NULL,
  verifier_hash TEXT NOT NULL,
  verifier_enc TEXT NOT NULL,
  key_version INTEGER NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  consumed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS oauth_bindings (
  tenant_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  account TEXT NOT NULL,
  token_version INTEGER NOT NULL DEFAULT 1,
  envelope TEXT NOT NULL,
  key_version INTEGER NOT NULL,
  origin TEXT NOT NULL,
  scope_policy TEXT NOT NULL,
  expires_at REAL,
  refresh_status TEXT NOT NULL DEFAULT 'idle',
  refresh_lease_until REAL NOT NULL DEFAULT 0,
  refresh_attempt TEXT,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  PRIMARY KEY (tenant_id, provider, account)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_oauth_binding_account
  ON oauth_bindings (provider, account);
CREATE TABLE IF NOT EXISTS oauth_tombstones (
  tenant_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  account TEXT NOT NULL,
  created_at REAL NOT NULL,
  PRIMARY KEY (tenant_id, provider, account)
);
CREATE TABLE IF NOT EXISTS oauth_refresh_consumed (
  refresh_hash TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  account TEXT NOT NULL,
  created_at REAL NOT NULL,
  still_current INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, provider, account, refresh_hash)
);
CREATE TABLE IF NOT EXISTS oauth_secret_switch (
  provider TEXT PRIMARY KEY,
  window_started_at REAL NOT NULL,
  old_secret_hash TEXT NOT NULL,
  new_secret_hash TEXT NOT NULL,
  operator TEXT NOT NULL,
  created_at REAL NOT NULL,
  rolled_back_at REAL
);
CREATE TABLE IF NOT EXISTS oauth_refresh_journal (
  attempt_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  account TEXT NOT NULL,
  token_version INTEGER NOT NULL,
  status TEXT NOT NULL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
"""


class OAuthError(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def _now():
    return time.time()


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def ensure_schema(conn):
    conn.executescript(_SCHEMA)
    cols = {r[1] for r in conn.execute(
        "PRAGMA table_info(oauth_refresh_consumed)")}
    if "still_current" not in cols:
        conn.execute(
            "ALTER TABLE oauth_refresh_consumed ADD COLUMN "
            "still_current INTEGER NOT NULL DEFAULT 0")
    # B-C3 r3 migration: consumed rows are scoped by
    # tenant+provider+account. A legacy table keyed by
    # refresh_hash alone lets one tenant's replay poison
    # another tenant/provider/account presenting the same
    # token value; rebuild it under the scoped PK, keeping
    # every row.
    pk = [r[1] for r in sorted(
        (r for r in conn.execute(
            "PRAGMA table_info(oauth_refresh_consumed)") if r[5]),
        key=lambda r: r[5])]
    if pk != ["tenant_id", "provider", "account", "refresh_hash"]:
        # Individual executes, not executescript: pooled
        # connections forbid executescript inside a
        # transaction (implicit commit).
        conn.execute(
            "CREATE TABLE oauth_refresh_consumed_scoped ("
            "refresh_hash TEXT NOT NULL, "
            "tenant_id TEXT NOT NULL, provider TEXT NOT NULL, "
            "account TEXT NOT NULL, created_at REAL NOT NULL, "
            "still_current INTEGER NOT NULL DEFAULT 0, "
            "PRIMARY KEY (tenant_id, provider, account, "
            "refresh_hash))")
        conn.execute(
            "INSERT OR IGNORE INTO oauth_refresh_consumed_scoped "
            "SELECT refresh_hash, tenant_id, provider, account, "
            "created_at, still_current "
            "FROM oauth_refresh_consumed")
        conn.execute("DROP TABLE oauth_refresh_consumed")
        conn.execute(
            "ALTER TABLE oauth_refresh_consumed_scoped "
            "RENAME TO oauth_refresh_consumed")
    switch_cols = {r[1] for r in conn.execute(
        "PRAGMA table_info(oauth_secret_switch)")}
    if "rolled_back_at" not in switch_cols:
        conn.execute(
            "ALTER TABLE oauth_secret_switch ADD COLUMN "
            "rolled_back_at REAL")


