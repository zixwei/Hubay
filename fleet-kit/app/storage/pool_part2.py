_registry_lock = threading.Lock()
_pools = OrderedDict()  # canonical key -> _Pool (LRU)


def _get_pool(path):
    key = _canonical(path)
    with _registry_lock:
        pool = _pools.get(key)
        if pool is not None and not pool.draining:
            _pools.move_to_end(key)
            return pool
        pool = _Pool(key, str(path), _CONFIG)
        _pools[key] = pool
        _pools.move_to_end(key)
        # Evict least-recently-used idle pools so switching database
        # paths (tests, tenant moves) does not leak their fds. Busy
        # pools are left alone; the cap is a leak guard, not a hard
        # correctness limit.
        while len(_pools) > _MAX_POOLS:
            evicted = False
            for old_key, old in list(_pools.items()):
                if old_key == key:
                    continue
                with old.cond:
                    idle_pool = old.in_use == 0 and not old.waiters
                if idle_pool:
                    del _pools[old_key]
                    old.close_idle()
                    evicted = True
                    break
            if not evicted:
                break
        return pool


class _Cursor:
    """Cursor wrapper invalidated when its connection is returned."""

    def __init__(self, owner, cursor):
        # Strong ref: cursor.connection must keep the borrow alive
        # (sqlite3 cursors keep their connection alive too). The
        # owner only weak-refs cursors, so no cycle blocks GC.
        self._owner = owner
        self._cursor = cursor

    @property
    def connection(self):
        """The borrowed connection wrapper (sqlite3 Cursor.connection)."""
        return self._owner

    def _check(self):
        owner = self._owner
        if owner._returned:
            raise PoolConnectionReturned(
                "cursor used after its connection was returned to the pool")
        return self._cursor

    def execute(self, sql, parameters=()):
        self._check()
        self._owner._note_sql(sql)
        try:
            self._cursor.execute(
                _clean_text(sql), _clean_params(parameters))
        except sqlite3.OperationalError as exc:
            self._owner._note_error(exc)
            raise
        return self

    def executemany(self, sql, seq):
        self._check()
        try:
            self._cursor.executemany(
                _clean_text(sql), [_clean_params(row) for row in seq])
        except sqlite3.OperationalError as exc:
            self._owner._note_error(exc)
            raise
        return self

    def fetchone(self):
        return self._check().fetchone()

    def fetchall(self):
        return self._check().fetchall()

    def fetchmany(self, size=None):
        cur = self._check()
        return cur.fetchmany() if size is None else cur.fetchmany(size)

    def close(self):
        try:
            self._cursor.close()
        except Exception:
            pass

    def __iter__(self):
        return iter(self._check())

    def __next__(self):
        return next(self._check())

    @property
    def rowcount(self):
        return self._check().rowcount

    @property
    def lastrowid(self):
        return self._check().lastrowid

    @property
    def description(self):
        return self._check().description

    @property
    def arraysize(self):
        return self._check().arraysize

    @arraysize.setter
    def arraysize(self, value):
        self._check().arraysize = value


class PooledConnection:
    """Borrowed connection. ``with`` exit commits/rolls back and
    returns it to the pool (the close sqlite3's own context manager
    never did); ``close()`` returns it too. Both are idempotent, and
    any use after return raises PoolConnectionReturned."""

    def __init__(self, pool, entry, *, pooled=True):
        self._pool = pool
        self._entry = entry
        self._pooled = pooled
        self._returned = False
        self._destroy_on_release = False
        self._cursors = []
        self._held_token = None
        self._on_commit = []
        self._savepoint_seq = 0
        self._borrowed_at = time.monotonic()
        self._route = _route.get()

    # -- lifecycle ---------------------------------------------------
    def __enter__(self):
        self._check()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._returned:
            return False
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        except Exception:
            self._destroy_on_release = True
            self._release()
            raise
        self._release()
        return False

    def close(self):
        if self._returned:
            return
        rollback = False
        try:
            rollback = self._entry.conn.in_transaction
            if rollback:
                self._entry.conn.rollback()
        except Exception:
            self._destroy_on_release = True
        self._release(rollback_on_return=rollback)

    def on_commit(self, callback):
        """Run callback after this borrow's transaction commits.
        Discarded on rollback/close-without-commit. Used to wake
        long-poll waiters only once a delivery row is visible."""
        self._check()
        self._on_commit.append(callback)

    def _next_savepoint_name(self):
        self._savepoint_seq += 1
        return f"octopus_nested_{self._savepoint_seq}"

    def _run_on_commit(self):
        callbacks, self._on_commit = self._on_commit, []
        for callback in callbacks:
            try:
                callback()
            except Exception:
                log.warning("on_commit callback failed", exc_info=True)

    def _release(self, rollback_on_return=False):
        if self._returned:
            return
        self._returned = True
        self._on_commit = []
        _record_hold(self._route,
                     (time.monotonic() - self._borrowed_at) * 1000.0)
        for ref in self._cursors:
            cur = ref()
            if cur is not None:
                cur.close()
        self._cursors = []
        if self._held_token is not None:
            try:
                _held.reset(self._held_token)
            except (ValueError, LookupError):
                # Released from a different context than borrowed
                # (e.g. handed to another thread): drop this borrow
                # from the current context's stack if present.
                stack = _held.get()
                key = self._pool.key if self._pool else None
                lst = [e for e in stack if e[0] != key]
                if len(lst) != len(stack):
                    _held.set(tuple(lst))
            self._held_token = None
        if self._pooled and self._pool is not None:
            self._pool.release(
                self._entry,
                destroy=self._destroy_on_release,
                rollback_on_return=rollback_on_return,
            )
        else:
            try:
                self._entry.conn.close()
            except Exception:
                pass

    def __del__(self):
        # Leak accounting only: never return from a finalizer (thread
        # and state are uncontrolled); just make the leak visible.
        try:
            if not self._returned and self._pool is not None:
                with self._pool.cond:
                    self._pool.stats["leak_total"] += 1
                log.warning(
                    "pooled connection for %s garbage-collected without "
                    "being returned (missing with/close)", self._pool.key)
        except Exception:
            pass

    # -- helpers -----------------------------------------------------
    def _check(self):
        if self._returned:
            raise PoolConnectionReturned(
                "connection used after being returned to the pool")
        return self._entry.conn

    def _note_sql(self, sql):
        # Nothing to track today: reset restores synchronous /
        # isolation / row_factory unconditionally. Kept as the hook
        # for future per-borrow state.
        return None

    def _note_error(self, exc):
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            if self._pool is not None:
                with self._pool.cond:
                    self._pool.stats["locked_total"] += 1

    def _wrap_cursor(self, cursor):
        wrapped = _Cursor(self, cursor)
        self._cursors.append(weakref.ref(wrapped))
        return wrapped

    # -- sqlite3.Connection surface used by the codebase -------------
    def execute(self, sql, parameters=()):
        conn = self._check()
        self._note_sql(sql)
        try:
            return self._wrap_cursor(
                conn.execute(_clean_text(sql), _clean_params(parameters)))
        except sqlite3.OperationalError as exc:
            self._note_error(exc)
            raise

    def executemany(self, sql, seq):
        conn = self._check()
        try:
            return self._wrap_cursor(conn.executemany(
                _clean_text(sql), [_clean_params(row) for row in seq]))
        except sqlite3.OperationalError as exc:
            self._note_error(exc)
            raise

    def executescript(self, script):
        conn = self._check()
        if conn.in_transaction:
            # sqlite3 executescript implicitly commits any pending
            # transaction first; inside a borrow that would silently
            # commit the caller's (or an outer borrow's) work.
            raise PoolApiForbidden(
                "executescript inside a transaction is forbidden on "
                "pooled connections (implicit commit)")
        try:
            return self._wrap_cursor(
                conn.executescript(_clean_text(script)))
        except sqlite3.OperationalError as exc:
            self._note_error(exc)
            raise

    def cursor(self):
        return self._wrap_cursor(self._check().cursor())

    def commit(self):
        conn = self._check()
        try:
            conn.commit()
            self._run_on_commit()
        except sqlite3.OperationalError as exc:
            self._note_error(exc)
            self._destroy_on_release = True
            raise
        except Exception:
            self._destroy_on_release = True
            raise

    def rollback(self):
        conn = self._check()
        self._on_commit = []
        try:
            conn.rollback()
        except Exception:
            self._destroy_on_release = True
            raise

    @property
    def in_transaction(self):
        return self._check().in_transaction

    @property
    def total_changes(self):
        return self._check().total_changes

    @property
    def isolation_level(self):
        return self._check().isolation_level

    @isolation_level.setter
    def isolation_level(self, value):
        self._check().isolation_level = value

    @property
    def row_factory(self):
        return self._check().row_factory

    @row_factory.setter
    def row_factory(self, value):
        self._check().row_factory = value

    @property
    def text_factory(self):
        return self._check().text_factory

    @text_factory.setter
    def text_factory(self, value):
        self._check().text_factory = value

    # -- forbidden: would leak the raw connection or pollute the
    # next borrower. Static audit 2026-12-16: no call sites use these.
    def set_authorizer(self, *a, **kw):
        raise PoolApiForbidden("set_authorizer is forbidden on pooled connections")

    def set_trace_callback(self, *a, **kw):
        raise PoolApiForbidden("set_trace_callback is forbidden on pooled connections")

    def set_progress_handler(self, *a, **kw):
        raise PoolApiForbidden("set_progress_handler is forbidden on pooled connections")

    def backup(self, *a, **kw):
        raise PoolApiForbidden("backup is forbidden on pooled connections")

    def iterdump(self, *a, **kw):
        raise PoolApiForbidden("iterdump is forbidden on pooled connections")

    def create_function(self, *a, **kw):
        raise PoolApiForbidden("create_function is forbidden on pooled connections")

    def create_aggregate(self, *a, **kw):
        raise PoolApiForbidden("create_aggregate is forbidden on pooled connections")

    def create_collation(self, *a, **kw):
        raise PoolApiForbidden("create_collation is forbidden on pooled connections")


