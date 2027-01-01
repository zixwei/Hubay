class _ReentrantHandle:
    """Nested borrow in the same context: shares the outer borrow's
    single pooled connection instead of taking a second one (one
    request, one connection), with SAVEPOINT transaction semantics
    (B3, 2026-12-19):

    - Inner entry inside an open outer transaction sets a savepoint.
      Inner commit RELEASEs it (writes merge into the outer
      transaction; the outer exit still decides commit/rollback).
      Inner rollback / exception ROLLBACKs TO the savepoint and
      RELEASEs it: only the inner writes are undone, outer writes
      before and after survive. (The old rollback-only flag silently
      discarded the whole outer transaction when an inner failure
      was caught and swallowed, e.g. prune inside the lease sweep.)
    - Inner entry with no open outer transaction sets no savepoint:
      a savepoint there would be the outermost one and RELEASE would
      commit early. Inner writes open the transaction themselves, so
      an inner rollback rolls back exactly those writes; an inner
      commit then fences later inner writes behind a fresh savepoint.
    - on_commit callbacks registered inside a rolled-back inner scope
      are discarded with it; outer-scope callbacks still fire.
    - After close() any use raises PoolConnectionReturned (M1),
      mirroring the outer wrapper. Bare close() without commit /
      rollback merges inner writes into the outer transaction
      (RELEASE), leaving the decision to the outer exit.

    Attribute access otherwise delegates to the outer
    PooledConnection."""

    def __init__(self, wrapper, token):
        object.__setattr__(self, "_wrapper", wrapper)
        object.__setattr__(self, "_token", token)
        object.__setattr__(self, "_closed", False)
        object.__setattr__(self, "_savepoint", None)
        object.__setattr__(self, "_on_commit_mark",
                           len(wrapper._on_commit))
        self._fence()

    # -- internals ---------------------------------------------------
    def _w(self):
        return object.__getattribute__(self, "_wrapper")

    def _check_open(self):
        if object.__getattribute__(self, "_closed"):
            raise PoolConnectionReturned(
                "nested connection handle used after close")

    def _fence(self):
        """Set a savepoint for subsequent inner writes, if a
        transaction is open to nest it in."""
        wrapper = self._w()
        conn = wrapper._entry.conn
        if object.__getattribute__(self, "_savepoint") is None \
                and conn.in_transaction:
            name = wrapper._next_savepoint_name()
            conn.execute(f"SAVEPOINT {name}")
            object.__setattr__(self, "_savepoint", name)

    def _release_savepoint(self, *, rollback=False):
        name = object.__getattribute__(self, "_savepoint")
        if name is None:
            return False
        object.__setattr__(self, "_savepoint", None)
        conn = self._w()._entry.conn
        try:
            if rollback:
                conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
        except sqlite3.OperationalError as exc:
            if "no such savepoint" not in str(exc).lower():
                raise
            # Outer handle committed/rolled back while this inner
            # scope was open; the savepoint died with that
            # transaction and there is nothing left to undo/merge.
            log.warning("nested savepoint %s already gone (%s)",
                        name, exc)
        return True

    # -- delegation --------------------------------------------------
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        self._check_open()
        return getattr(self._w(), name)

    def __setattr__(self, name, value):
        self._check_open()
        setattr(self._w(), name, value)

    # -- lifecycle ---------------------------------------------------
    def __enter__(self):
        self._check_open()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self.close()
        return False

    def commit(self):
        """Merge inner writes into the outer transaction (RELEASE
        savepoint). The outermost borrow still commits for real."""
        self._check_open()
        self._release_savepoint()
        # Callbacks registered so far belong to the outer scope now.
        object.__setattr__(self, "_on_commit_mark",
                           len(self._w()._on_commit))
        self._fence()

    def rollback(self):
        """Undo only this inner scope's writes (ROLLBACK TO
        savepoint); outer writes survive."""
        self._check_open()
        wrapper = self._w()
        mark = object.__getattribute__(self, "_on_commit_mark")
        del wrapper._on_commit[mark:]
        if not self._release_savepoint(rollback=True):
            conn = wrapper._entry.conn
            if conn.in_transaction:
                # No savepoint was set at entry (no outer transaction
                # then), so this transaction holds only inner writes.
                conn.rollback()
        object.__setattr__(self, "_on_commit_mark",
                           len(wrapper._on_commit))
        self._fence()

    def close(self):
        if object.__getattribute__(self, "_closed"):
            return
        try:
            self._release_savepoint()
        finally:
            object.__setattr__(self, "_closed", True)
            try:
                _held.reset(object.__getattribute__(self, "_token"))
            except (ValueError, LookupError):
                pass

def connect(path):
    """Borrow a connection for ``path`` (pooled unless disabled).

    Reentrant: a nested borrow for the same database in the same
    execution context shares the outer connection (see
    _ReentrantHandle) instead of draining a second pool slot."""
    key = _canonical(path)
    stack = _held.get()
    depth = sum(1 for entry_key, _ in stack if entry_key == key)
    if _CONFIG.enabled and depth >= _CONFIG.nested_max:
        pool = _get_pool(path)
        with pool.cond:
            pool.stats["nested_fast_fail_total"] += 1
        log.warning(
            "nested borrow depth %s for %s exceeds cap %s; recursive "
            "borrowing is a bug, not a reason to enlarge the pool",
            depth + 1, key, _CONFIG.nested_max)
        raise NestedPoolExhausted(
            f"nested borrow depth exceeds {_CONFIG.nested_max}")
    if _CONFIG.enabled and depth >= 1:
        outer = next(wrapper for entry_key, wrapper in stack
                     if entry_key == key and wrapper is not None)
        token = _held.set(stack + ((key, outer),))
        return _ReentrantHandle(outer, token)
    token = _held.set(stack + ((key, None),))
    try:
        if not _CONFIG.enabled:
            pool = _Pool(key, str(path), _CONFIG)
            entry = _Entry(pool._create_conn())
            wrapper = PooledConnection(pool, entry, pooled=False)
        else:
            pool = _get_pool(path)
            entry = pool.acquire(depth)
            wrapper = PooledConnection(pool, entry, pooled=True)
    except Exception:
        _held.reset(token)
        raise
    # Publish the wrapper so nested borrows can share it. The token
    # still resets to the pre-borrow stack on release.
    _held.set(stack + ((key, wrapper),))
    wrapper._held_token = token
    return wrapper


def pool_stats():
    """Snapshot of every live pool, for /health / observability."""
    with _registry_lock:
        pools = list(_pools.values())
    return {
        "enabled": _CONFIG.enabled,
        "size": _CONFIG.size,
        "wait_seconds": _CONFIG.wait_seconds,
        "queue_max": _CONFIG.queue_max,
        "busy_timeout_ms": _CONFIG.busy_timeout_ms,
        "pools": [p.snapshot() for p in pools],
        "hold_by_route": hold_stats(),
    }


def _reset_for_tests(**overrides):
    """Test-only: close all pools and re-snapshot config with overrides.

    Production code must not call this; pool parameters are a
    process-start snapshot by design.
    """
    global _CONFIG
    with _registry_lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close_idle()
    _CONFIG = _Config(**overrides)
    _held.set(())
    with _hold_lock:
        _hold_stats.clear()
