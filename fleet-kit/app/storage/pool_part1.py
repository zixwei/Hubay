
log = logging.getLogger(__name__)


# PR310 F6r-residual phase 2: the ONE storage-layer TEXT-bind
# sanitizer. Every sqlite call in the Hub goes through this pool
# wrapper (no other sqlite3.connect in app/), so cleaning bind
# parameters here covers every table/column/entry path at the
# shared boundary instead of per-caller cleaning (the pattern
# rounds 6-8 kept re-FAILing on: approval payloads cleaned, then
# insert_task / group name / blackboard / audit binds still raw).
# Lone surrogates -> U+FFFD, valid pairs combine; same degradation
# as app.messaging.clean_surrogates (reimplemented here so the
# pool stays import-cycle-free: storage/__init__ imports both).
def _clean_text(value):
    if not isinstance(value, str):
        return value
    if not any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        return value
    out = []
    i = 0
    while i < len(value):
        code = ord(value[i])
        if 0xD800 <= code <= 0xDBFF and i + 1 < len(value) \
                and 0xDC00 <= ord(value[i + 1]) <= 0xDFFF:
            out.append(chr(0x10000 + ((code - 0xD800) << 10)
                           + (ord(value[i + 1]) - 0xDC00)))
            i += 2
        elif 0xD800 <= code <= 0xDFFF:
            out.append("\ufffd")
            i += 1
        else:
            out.append(value[i])
            i += 1
    return "".join(out)


def _clean_params(parameters):
    """Clean every str in a bind parameter set (tuple/list/dict).
    Bytes and non-str scalars pass through untouched."""
    if isinstance(parameters, dict):
        return {_clean_text(k): _clean_params(v)
                for k, v in parameters.items()}
    if isinstance(parameters, (list, tuple)):
        cleaned = [_clean_params(v) for v in parameters]
        return tuple(cleaned) if isinstance(parameters, tuple) else cleaned
    return _clean_text(parameters)


def _tolerant_text_factory(raw: bytes) -> str:
    """Read tolerance matching list_messages: a stored TEXT value
    carrying lone-surrogate bytes (CESU-8) or other invalid UTF-8
    degrades to U+FFFD instead of raising UnicodeDecodeError and
    500ing every read of that row (tasks.title/failure_reason,
    group_chats.name, blackboard content, ...)."""
    try:
        # CESU-8 surrogate bytes decode to the surrogate code
        # point, then clean to one U+FFFD (valid pairs combine).
        return _clean_text(raw.decode("utf-8", "surrogatepass"))
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace")


# PR310 round 9: the BLOB storage-class sibling of the TEXT-class
# fix above. text_factory only fires for TEXT-class values; a TEXT
# column holding a BLOB-class value (raw sqlite write / pre-fix
# tooling / bytes bind -- bytes binds pass through _clean_params
# untouched so legitimate binary is never corrupted on write)
# reads back as Python bytes and 500s every consumer expecting
# str (tasks.title, group_chats.name, blackboard content,
# messages.payload, ...). The row factory is the one read-model
# materialization point every query passes through, so bytes in
# text/JSON-expected columns coerce to tolerant text here --
# field-aware, not blind: the schema's only legitimate BLOB
# column, artifact_chunks.data, keeps its exact bytes (identified
# by column name 'data' alongside its 'chunk_id' sibling, so a
# text column merely named data elsewhere would still clean).
_LEGIT_BLOB_COLUMNS = frozenset({"data"})


def _tolerant_row_factory(cursor, row):
    if not any(isinstance(v, (bytes, bytearray, memoryview))
               for v in row):
        return sqlite3.Row(cursor, row)
    names = [d[0] for d in cursor.description or ()]
    legit_blob_row = "chunk_id" in names
    values = tuple(
        v if not isinstance(v, (bytes, bytearray, memoryview))
        or (legit_blob_row and names[i] in _LEGIT_BLOB_COLUMNS)
        else _tolerant_text_factory(bytes(v))
        for i, v in enumerate(row))
    return sqlite3.Row(cursor, values)


class PoolExhausted(Exception):
    """No connection became available within the borrow wait budget.

    Raised only at borrow time: the borrower has not written anything
    through this connection, so the request is safe to retry (for
    nested borrows the outer transaction rolls back first).
    """


class NestedPoolExhausted(PoolExhausted):
    """A nested borrow failed fast to break hold-and-wait deadlock,
    or the nested depth cap was exceeded."""


class PoolConnectionReturned(Exception):
    """A pooled connection/cursor was used after being returned."""


class PoolApiForbidden(Exception):
    """An API that would leak or pollute the pooled connection
    (authorizer/trace/progress callbacks, backup, iterdump,
    executescript inside a transaction) was called."""


def _env_int(name, default, lo, hi):
    raw = os.environ.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        log.warning("%s=%r is not an integer; using default %s", name, raw, default)
        return default
    clamped = max(lo, min(hi, value))
    if clamped != value:
        log.warning("%s=%s clamped to %s", name, value, clamped)
    return clamped


def _env_float(name, default, lo, hi):
    raw = os.environ.get(name, "")
    if raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        log.warning("%s=%r is not a number; using default %s", name, raw, default)
        return default
    clamped = max(lo, min(hi, value))
    if clamped != value:
        log.warning("%s=%s clamped to %s", name, value, clamped)
    return clamped


class _Config:
    """Pool parameters, snapshotted once at import (process start)."""

    def __init__(self, **overrides):
        self.enabled = os.environ.get(
            "AI_FLEET_DB_POOL_ENABLED", "1").strip().lower() not in (
                "0", "false", "no", "")
        self.size = _env_int("AI_FLEET_DB_POOL_SIZE", 8, 1, 64)
        self.wait_seconds = _env_float(
            "AI_FLEET_DB_POOL_WAIT_SECONDS", 2.0, 0.0, 60.0)
        self.queue_max = _env_int(
            "AI_FLEET_DB_POOL_QUEUE_MAX", self.size * 2, 0, 1024)
        self.busy_timeout_ms = _env_int(
            "AI_FLEET_DB_BUSY_TIMEOUT_MS", 5000, 0, 120000)
        sync = os.environ.get("AI_FLEET_DB_SYNCHRONOUS", "NORMAL").strip().upper()
        if sync not in ("OFF", "NORMAL", "FULL", "EXTRA"):
            log.warning("AI_FLEET_DB_SYNCHRONOUS=%r invalid; using NORMAL", sync)
            sync = "NORMAL"
        self.synchronous = sync
        self.nested_max = _env_int("AI_FLEET_DB_POOL_NESTED_MAX", 4, 1, 64)
        for key, value in overrides.items():
            setattr(self, key, value)


_CONFIG = _Config()


def borrow_capacity(config=None):
    """Max concurrent borrowers before PoolExhausted (size + queue).

    Returns None when pooling is disabled (every borrow creates a
    fresh connection, so there is no queue to overflow).
    """
    cfg = _CONFIG if config is None else config
    if not cfg.enabled:
        return None
    return cfg.size + cfg.queue_max


def clamp_threadpool_tokens(requested, config=None):
    """Cap sync-handler threadpool tokens at the pool borrow capacity.

    Sync handlers borrow pool connections; admitting more concurrent
    handlers than size + queue_max turns graceful threadpool queueing
    into PoolExhausted errors under burst (PR #337 B2: production
    pool 32 + 64 = 96, tokens 128 -> ~90/200 burst requests failed).
    The cap therefore derives from the pool config and binds the
    default and any env override alike. With pooling disabled there
    is no borrow queue, so only the absolute ceiling applies.
    """
    tokens = max(1, min(int(requested), 512))
    capacity = borrow_capacity(config)
    if capacity is not None:
        tokens = max(1, min(tokens, capacity))
    return tokens

# Per-execution-context stack of (canonical_path,) borrows currently
# held. Immutable tuple + token reset so copied contexts (anyio
# threadpool) never share a mutable stack.
_held = contextvars.ContextVar("ai_fleet_db_held", default=())

# Route label for borrow hold-time attribution, set by the HTTP
# middleware (main.py) per request. Borrows outside a request
# (background loops, CLI) record under "".
_route = contextvars.ContextVar("ai_fleet_db_route", default="")


def set_route(label):
    """Tag borrows in this context with a route label for hold-time
    stats. Returns a token for reset_route()."""
    return _route.set(label or "")


def reset_route(token):
    try:
        _route.reset(token)
    except (ValueError, LookupError):
        pass


_hold_lock = threading.Lock()
_hold_stats = {}  # route -> [count, total_ms, max_ms, over_1s]
# Route labels are templates (main._tag_db_route), so the key space is
# the route table; the cap is a hard bound anyway so a bad label
# source can never grow this dict (and /health) without limit (B1).
_HOLD_STATS_MAX_KEYS = 512
_HOLD_OVERFLOW_ROUTE = "(other)"


def _record_hold(route, held_ms):
    # Background borrows and gate short-circuits carry no route label;
    # they record under one fixed key, never "" (B-CI-LABEL #379).
    route = ((route or "").strip() or "(background)")[:200]
    with _hold_lock:
        if route not in _hold_stats \
                and len(_hold_stats) >= _HOLD_STATS_MAX_KEYS:
            route = _HOLD_OVERFLOW_ROUTE
        row = _hold_stats.setdefault(route, [0, 0.0, 0.0, 0])
        row[0] += 1
        row[1] += held_ms
        row[2] = max(row[2], held_ms)
        if held_ms >= 1000.0:
            row[3] += 1


def hold_stats():
    """Borrow hold time by route: who keeps connections longest.
    Sorted by total hold descending, top 20."""
    with _hold_lock:
        rows = [
            {"route": route or "(background)", "borrows": count,
             "total_hold_ms": round(total, 1),
             "avg_hold_ms": round(total / count, 2) if count else 0.0,
             "max_hold_ms": round(max_ms, 1), "over_1s": over}
            for route, (count, total, max_ms, over)
            in _hold_stats.items()]
    rows.sort(key=lambda r: r["total_hold_ms"], reverse=True)
    return rows[:20]

_MAX_POOLS = 4
_MAX_AGE_SECONDS = 30 * 60
_MAX_IDLE_SECONDS = 5 * 60
_PING_AFTER_IDLE_SECONDS = 30
_CHECKPOINT_EVERY_RETURNS = 200
_CHECKPOINT_WAL_BYTES = 16 * 1024 * 1024
_CHECKPOINT_MIN_INTERVAL = 5.0


def _canonical(path):
    if path == ":memory:":
        return ":memory:"
    return os.path.normcase(os.path.realpath(str(path)))


class _Entry:
    __slots__ = ("conn", "created_at", "idle_since", "lifetime")

    def __init__(self, conn):
        self.conn = conn
        self.created_at = time.monotonic()
        self.idle_since = self.created_at
        # Random jitter so pooled connections do not all expire at once.
        self.lifetime = _MAX_AGE_SECONDS * random.uniform(0.8, 1.2)


class _Pool:
    def __init__(self, key, path, cfg):
        self.key = key
        self.path = path
        self.cfg = cfg
        # :memory: databases are per-connection; pooling several would
        # silently give each borrower a different database. Force one
        # shared connection, serialized by the pool.
        self.size = 1 if key == ":memory:" else cfg.size
        self.cond = threading.Condition()
        self.idle = []          # list[_Entry]
        self.total = 0          # idle + in use + being created
        self.in_use = 0
        self.waiters = deque()  # FIFO tickets
        self.next_ticket = 0
        self.wal_ready = False
        self._wal_lock = threading.Lock()
        self.draining = False
        self.returns_since_checkpoint = 0
        self.last_checkpoint_at = 0.0
        self.stats = {
            "exhausted_total": 0,
            "queue_full_total": 0,
            "nested_fast_fail_total": 0,
            "destroyed_total": 0,
            "leak_total": 0,
            "locked_total": 0,
            "rollback_on_return_total": 0,
            "wait_ms_total": 0.0,
            "wait_ms_max": 0.0,
        }

    # -- creation ----------------------------------------------------
    def _create_conn(self):
        path = Path(self.path)
        if self.key != ":memory:" and path.parent != Path("."):
            path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(path),
            timeout=self.cfg.busy_timeout_ms / 1000.0,
            check_same_thread=False,
        )
        try:
            conn.row_factory = _tolerant_row_factory
            conn.text_factory = _tolerant_text_factory
            conn.execute(f"PRAGMA busy_timeout = {int(self.cfg.busy_timeout_ms)}")
            conn.execute("PRAGMA wal_autocheckpoint = 1000")
            conn.execute(f"PRAGMA synchronous = {self.cfg.synchronous}")
            if self.key != ":memory:" and not self.wal_ready:
                # Serialize first-connection WAL setup per pool:
                # PRAGMA journal_mode needs exclusive access and does
                # not reliably honor busy_timeout, so two concurrent
                # first creators (e.g. a background loop racing
                # init_db on a fresh database) get "database is
                # locked". Retry briefly for the cross-process case.
                with self._wal_lock:
                    if not self.wal_ready:
                        deadline = time.monotonic() + 5.0
                        while True:
                            try:
                                row = conn.execute(
                                    "PRAGMA journal_mode = WAL").fetchone()
                                break
                            except sqlite3.OperationalError as exc:
                                if ("locked" not in str(exc).lower()
                                        or time.monotonic() >= deadline):
                                    raise
                                time.sleep(0.05)
                        mode = row[0] if row else None
                        if str(mode).lower() != "wal":
                            raise RuntimeError(
                                "could not enable WAL journal mode "
                                f"(got {mode!r})")
                        self.wal_ready = True
        except Exception:
            conn.close()
            raise
        return conn

    # -- borrow ------------------------------------------------------
    def acquire(self, nested_depth):
        wait = self.cfg.wait_seconds
        if nested_depth >= 1:
            wait = min(0.5, wait)
        deadline = time.monotonic() + wait
        started = time.monotonic()
        ticket = None
        while True:
            entry = None
            create = False
            with self.cond:
                at_head = not self.waiters or (
                    ticket is not None and self.waiters[0] == ticket)
                if at_head and not self.draining:
                    entry = self._take_idle_locked()
                    if entry is None and self.total < self.size:
                        self.total += 1
                        create = True
                    if entry is not None or create:
                        if ticket is not None:
                            self.waiters.popleft()
                            self.cond.notify_all()
                        self.in_use += 1
                if entry is None and not create:
                    if ticket is None:
                        if nested_depth >= 1 and self.waiters:
                            # Hold-and-wait would deadlock the pool:
                            # fail fast so the outer transaction rolls
                            # back and the request retries with backoff.
                            self.stats["nested_fast_fail_total"] += 1
                            raise NestedPoolExhausted(
                                "nested borrow while pool is contended")
                        # Reject only when total concurrent borrowers
                        # (holders + waiters) reach capacity. Counting
                        # waiters alone rejects new arrivals during
                        # churn: holders release and leave while the
                        # queue is still full of not-yet-promoted
                        # waiters, so a borrower admitted under the
                        # capacity cap still hit queue-full (#337 B2
                        # burst probe: tokens=capacity, ~90/200
                        # exhausted). At true saturation (in_use ==
                        # size, waiters == queue_max) this rejects
                        # exactly as before.
                        if (len(self.waiters) >= self.cfg.queue_max
                                and self.in_use + len(self.waiters)
                                >= self.size + self.cfg.queue_max):
                            self.stats["queue_full_total"] += 1
                            raise PoolExhausted("connection pool wait queue full")
                        ticket = self.next_ticket
                        self.next_ticket += 1
                        self.waiters.append(ticket)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        if ticket in self.waiters:
                            self.waiters.remove(ticket)
                        self.cond.notify_all()
                        self.stats["exhausted_total"] += 1
                        if nested_depth >= 1:
                            self.stats["nested_fast_fail_total"] += 1
                            raise NestedPoolExhausted(
                                "nested borrow timed out waiting for a connection")
                        raise PoolExhausted(
                            "timed out waiting for a database connection")
                    self.cond.wait(timeout=remaining)
                    continue
            # Outside the lock: create or validate the entry.
            if create:
                try:
                    conn = self._create_conn()
                except Exception:
                    with self.cond:
                        self.total -= 1
                        self.in_use -= 1
                        self.cond.notify_all()
                    raise
                entry = _Entry(conn)
            elif time.monotonic() - entry.idle_since > _PING_AFTER_IDLE_SECONDS:
                try:
                    entry.conn.execute("SELECT 1").fetchone()
                except Exception:
                    self._destroy(entry)
                    with self.cond:
                        self.in_use -= 1
                        self.cond.notify_all()
                    continue  # retry once through the normal path
            waited_ms = (time.monotonic() - started) * 1000.0
            with self.cond:
                self.stats["wait_ms_total"] += waited_ms
                self.stats["wait_ms_max"] = max(
                    self.stats["wait_ms_max"], waited_ms)
            return entry

    def _take_idle_locked(self):
        now = time.monotonic()
        while self.idle:
            entry = self.idle.pop()
            if (now - entry.created_at > entry.lifetime
                    or now - entry.idle_since > _MAX_IDLE_SECONDS):
                self.total -= 1
                self.stats["destroyed_total"] += 1
                try:
                    entry.conn.close()
                except Exception:
                    pass
                continue
            return entry
        return None

    def _destroy(self, entry):
        with self.cond:
            self.total -= 1
            self.stats["destroyed_total"] += 1
            self.cond.notify_all()
        try:
            entry.conn.close()
        except Exception:
            pass

    # -- return ------------------------------------------------------
    def release(self, entry, *, destroy=False, rollback_on_return=False):
        """Reset and return entry, or destroy it if reset fails.

        Runs in the returning thread while it still exclusively owns
        the connection.
        """
        if rollback_on_return:
            with self.cond:
                self.stats["rollback_on_return_total"] += 1
        if not destroy:
            destroy = not self._reset(entry)
        if destroy:
            self._destroy(entry)
            with self.cond:
                self.in_use -= 1
                self.cond.notify_all()
            return
        self._maybe_checkpoint(entry)
        entry.idle_since = time.monotonic()
        with self.cond:
            self.in_use -= 1
            if self.draining:
                self.total -= 1
                close_it = True
            else:
                self.idle.append(entry)
                close_it = False
            self.cond.notify_all()
        if close_it:
            try:
                entry.conn.close()
            except Exception:
                pass

    def _reset(self, entry):
        conn = entry.conn
        try:
            if conn.in_transaction:
                conn.rollback()
                with self.cond:
                    self.stats["rollback_on_return_total"] += 1
            conn.isolation_level = ""
            conn.row_factory = _tolerant_row_factory
            conn.text_factory = _tolerant_text_factory
            conn.execute(f"PRAGMA synchronous = {self.cfg.synchronous}")
            dbs = conn.execute("PRAGMA database_list").fetchall()
            # "temp" appears once the temp schema is touched (our own
            # sqlite_temp_master check below does that); anything else
            # is ATTACH pollution.
            if {row[1] for row in dbs} - {"main", "temp"}:
                return False
            temp = conn.execute(
                "SELECT count(*) FROM sqlite_temp_master").fetchone()
            if temp and temp[0]:
                return False  # temp table pollution
        except Exception:
            return False
        return True

    def _maybe_checkpoint(self, entry):
        if self.key == ":memory:":
            return
        with self.cond:
            self.returns_since_checkpoint += 1
            due = self.returns_since_checkpoint >= _CHECKPOINT_EVERY_RETURNS
            now = time.monotonic()
            if not due and now - self.last_checkpoint_at >= _CHECKPOINT_MIN_INTERVAL:
                try:
                    wal_size = os.path.getsize(self.path + "-wal")
                except OSError:
                    wal_size = 0
                due = wal_size > _CHECKPOINT_WAL_BYTES
            if not due:
                return
            self.returns_since_checkpoint = 0
            self.last_checkpoint_at = now
        try:
            # PASSIVE never blocks readers/writers; busy just skips.
            entry.conn.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        except Exception:
            pass

    def close_idle(self):
        with self.cond:
            idle, self.idle = self.idle, []
            self.total -= len(idle)
            self.draining = True
            self.cond.notify_all()
        for entry in idle:
            try:
                entry.conn.close()
            except Exception:
                pass

    def snapshot(self):
        with self.cond:
            # No filesystem path: pool_stats is exposed on the
            # unauthenticated /health endpoint.
            return {
                "size": self.size,
                "total": self.total,
                "idle": len(self.idle),
                "in_use": self.in_use,
                "waiting": len(self.waiters),
                **self.stats,
            }


