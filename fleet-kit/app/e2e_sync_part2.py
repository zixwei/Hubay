def _encode_name(value: str) -> str:
    # Case-safe encoding for case-insensitive filesystems (NTFS,
    # APFS-default, exFAT): "_" -> "__", uppercase X -> "_x", every
    # other allowed character literal. Encoded names are all
    # lowercase, so "Fleet" and "fleet" stay distinct files even
    # where the filesystem folds case. Lowercase names encode to
    # themselves, so existing lowercase blobs keep their names.
    out = []
    for ch in value:
        if ch == "_":
            out.append("__")
        elif "A" <= ch <= "Z":
            out.append("_" + ch.lower())
        else:
            out.append(ch)
    return "".join(out)


def _decode_name(text: str):
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch == "_":
            if i + 1 >= len(text):
                return None
            nxt = text[i + 1]
            if nxt == "_":
                out.append("_")
            elif "a" <= nxt <= "z":
                out.append(nxt.upper())
            else:
                return None
            i += 2
        elif "A" <= ch <= "Z":
            return None  # encoded form never carries literal uppercase
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _blob_name(namespace: str, record_id: str) -> str:
    _check_name(namespace, "namespace")
    _check_name(record_id, "record id")
    # Length-prefixed encoded namespace: names may contain "--", so
    # a plain f"{ns}--{id}" separator is ambiguous ("a--b"/"c" vs
    # "a"/"b--c" collided). The prefix makes the split unambiguous.
    enc_ns = _encode_name(namespace)
    name = f"{len(enc_ns)}-{enc_ns}--{_encode_name(record_id)}.json"
    if len(name.encode("utf-8")) > _BLOB_NAME_MAX_BYTES:
        raise StoreError("namespace/record id too long for a blob name")
    return name


def _blob_prefix(namespace: str) -> str:
    _check_name(namespace, "namespace")
    enc_ns = _encode_name(namespace)
    return f"{len(enc_ns)}-{enc_ns}--"


def _ids_from_names(names, namespace: str) -> list:
    prefix = _blob_prefix(namespace)
    ids = []
    for name in names:
        if name.startswith(prefix) and name.endswith(".json"):
            encoded = name[len(prefix):-len(".json")]
            record_id = _decode_name(encoded)
            if (
                record_id is not None
                and NAME_PATTERN.match(record_id)
                and _encode_name(record_id) == encoded
            ):
                ids.append(record_id)
                if len(ids) > LIST_IDS_MAX:
                    raise StoreError("too many records in namespace listing")
    return sorted(ids)


def _envelope_bytes(envelope) -> bytes:
    if not isinstance(envelope, dict):
        raise StoreError("envelope must be a JSON object (dict)")
    # Iterative depth/length bound first: json.dumps recursion limits
    # vary by build, and a deep or oversized plant must fail typed
    # (and cheaply) on every platform, before dumps/encode allocates
    # a second full copy. The summed string length is a lower bound
    # on the JSON size, so exceeding the cap here means the encoded
    # form would exceed it too.
    stack = [(envelope, 0)]
    total_text = 0
    nodes = 0
    while stack:
        value, depth = stack.pop()
        nodes += 1
        if nodes > 1_000_000:
            raise StoreError("envelope has too many values")
        if depth > 200:
            raise StoreError("envelope is nested too deeply")
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(key, str):
                    total_text += len(key)
                stack.append((item, depth + 1))
        elif isinstance(value, (list, tuple)):
            stack.extend((v, depth + 1) for v in value)
        elif isinstance(value, str):
            total_text += len(value)
        elif _is_int(value) and value.bit_length() > 8 * ENVELOPE_MAX_BYTES:
            raise StoreError("envelope exceeds the size limit")
        if total_text > ENVELOPE_MAX_BYTES:
            raise StoreError("envelope exceeds the size limit")
    try:
        raw = json.dumps(envelope).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise StoreError("envelope is not JSON-serializable") from exc
    if len(raw) > ENVELOPE_MAX_BYTES:
        raise StoreError("envelope exceeds the size limit")
    return raw


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {_safe_repr(key)}")
        obj[key] = value
    return obj


def _parse_envelope_bytes(raw: bytes, source: str):
    if len(raw) > ENVELOPE_MAX_BYTES:
        raise MalformedEnvelopeError(f"{source} exceeds the envelope size limit")
    try:
        # ValueError covers JSONDecodeError and the int-string digit
        # limit; RecursionError covers deeply nested plants. The
        # store is untrusted, so both must surface typed.
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise StoreError(f"cannot read {source}: not valid JSON") from exc


class MemoryBlobStore:
    """In-process store, for tests and the embedded Hub."""

    def __init__(self):
        self._blobs = {}
        self._lock = threading.Lock()

    def put(self, namespace, record_id, envelope):
        stored = _parse_envelope_bytes(_envelope_bytes(envelope), "envelope")
        with self._lock:
            self._blobs[_blob_name(namespace, record_id)] = stored

    def compare_and_put(self, namespace, record_id, envelope, expected_ct):
        stored = _parse_envelope_bytes(_envelope_bytes(envelope), "envelope")
        name = _blob_name(namespace, record_id)
        with self._lock:
            current = self._blobs.get(name)
            if current is None:
                current_ct = None
            elif isinstance(current, dict) and isinstance(current.get("ct"), str):
                current_ct = current["ct"]
            else:
                # A plant with missing/non-text ct is not "no record":
                # it must never match expected_ct=None (or anything).
                current_ct = object()
            if current_ct != expected_ct:
                return False
            self._blobs[name] = stored
            return True

    def get(self, namespace, record_id):
        name = _blob_name(namespace, record_id)
        with self._lock:
            raw = self._blobs.get(name)
        if raw is None:
            raise RecordNotFoundError(f"no record {namespace}/{record_id}")
        if isinstance(raw, (bytes, bytearray)):
            return _parse_envelope_bytes(bytes(raw), name)
        # Round-trip through JSON so callers get a detached copy and
        # non-serializable plants fail typed, with the size cap.
        return _parse_envelope_bytes(_envelope_bytes(raw), name)

    def list_ids(self, namespace):
        with self._lock:
            names = list(self._blobs)
        return _ids_from_names(names, namespace)


class LocalDirBlobStore:
    """Directory store: a LAN share, a synced folder, a USB stick.

    Writes are atomic (unique temp file + rename in the same
    directory) so a reader never observes a half-written envelope
    and concurrent writers never share a temp path.
    """

    # Bounded wait for the cross-process store lock: a hung holder
    # must surface as StoreError, not block pushes forever. A crashed
    # holder releases the OS lock, so this only fires on a live hang.
    LOCK_TIMEOUT_SECONDS = 10.0

    def __init__(self, root):
        if not isinstance(root, (str, os.PathLike)):
            raise StoreError("store root must be a path")
        try:
            # Path() itself can raise raw TypeError/ValueError on a
            # hostile PathLike or a null-byte root; mkdir likewise.
            # Every constructor failure surfaces typed.
            raw_root = os.fspath(root)
            if not isinstance(raw_root, str) or not raw_root:
                raise StoreError("store root must be a non-empty path")
            self.root = Path(raw_root)
            self.root.mkdir(parents=True, exist_ok=True)
        except StoreError:
            raise
        except Exception as exc:  # incl. a hostile __fspath__
            raise StoreError("cannot create store directory") from exc
        if not self.root.is_dir():
            raise StoreError("store root is not a directory")
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def _store_lock(self):
        """Serialize writers across instances and processes.

        A per-instance threading.Lock cannot stop two processes (or
        two devices on a locking-honoring share) from interleaving
        compare_and_put's read-check-write and silently losing an
        acknowledged write, so the critical section also takes an
        OS file lock on a lockfile in the store directory. Where
        the medium does not propagate locks (a synced folder
        replicated between devices), writers can still race; docs
        state that scope exactly.
        """
        with self._lock:
            lock_path = self.root / ".e2e-sync.lock"
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            try:
                fd = os.open(lock_path, flags, 0o600)
            except OSError as exc:
                raise StoreError(f"cannot open store lockfile: {exc}") from exc
            try:
                # Non-blocking attempts against a deadline, so a hung
                # lock holder yields StoreError instead of an
                # unbounded wait.
                deadline = time.monotonic() + self.LOCK_TIMEOUT_SECONDS
                while True:
                    try:
                        if os.name == "nt":
                            import msvcrt
                            os.lseek(fd, 0, os.SEEK_SET)
                            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError as exc:
                        if time.monotonic() >= deadline:
                            raise StoreError(
                                "timed out waiting for the store lock"
                            ) from exc
                        time.sleep(0.01)
                yield
            finally:
                try:
                    if os.name == "nt":
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                os.close(fd)

    def _write(self, target: Path, raw: bytes) -> None:
        # Short temp name: it must not scale with the blob name, or
        # long-but-legal blob names exceed NAME_MAX via the temp.
        for _ in range(8):
            tmp = target.with_name(
                f".e2e-{os.getpid()}-{secrets.token_hex(8)}.tmp"
            )
            try:
                fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            except OSError as exc:
                raise StoreError(f"cannot write {target.name}: {exc}") from exc
            break
        else:
            raise StoreError(f"cannot write {target.name}: temp name collision")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            os.replace(tmp, target)
        except OSError as exc:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise StoreError(f"cannot write {target.name}: {exc}") from exc

    def put(self, namespace, record_id, envelope):
        target = self.root / _blob_name(namespace, record_id)
        raw = _envelope_bytes(envelope)
        with self._store_lock():
            self._write(target, raw)

    @staticmethod
    def _read_blob_capped(target: Path) -> bytes:
        # O_NONBLOCK + regular-file check: a FIFO (or device, or
        # directory) planted as a blob must fail typed instead of
        # blocking open()/read() waiting for a writer. Stream with
        # the cap: never materialize a whole planted file first.
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(target, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise StoreError(f"cannot read {target.name}: not a regular file")
            with os.fdopen(fd, "rb") as handle:
                fd = None
                return handle.read(ENVELOPE_MAX_BYTES + 1)
        finally:
            if fd is not None:
                os.close(fd)

    def compare_and_put(self, namespace, record_id, envelope, expected_ct):
        target = self.root / _blob_name(namespace, record_id)
        raw = _envelope_bytes(envelope)
        with self._store_lock():
            current_ct = None
            try:
                planted = self._read_blob_capped(target)
            except FileNotFoundError:
                planted = None
            except (OSError, SyncError):
                planted = b""
            if planted is not None:
                try:
                    parsed = _parse_envelope_bytes(planted, target.name)
                except SyncError:
                    parsed = None
                current_ct = (
                    parsed["ct"]
                    if isinstance(parsed, dict) and isinstance(parsed.get("ct"), str)
                    else object()  # missing/non-text ct never matches
                )
            if current_ct != expected_ct:
                return False
            self._write(target, raw)
            return True

    def get(self, namespace, record_id):
        target = self.root / _blob_name(namespace, record_id)
        try:
            raw = self._read_blob_capped(target)
        except FileNotFoundError:
            raise RecordNotFoundError(f"no record {namespace}/{record_id}") from None
        except SyncError:
            raise
        except OSError as exc:
            raise StoreError(f"cannot read {target.name}: {exc}") from exc
        return _parse_envelope_bytes(raw, target.name)

    def list_ids(self, namespace):
        prefix = _blob_prefix(namespace)
        names = []
        try:
            with os.scandir(self.root) as entries:
                for entry in entries:
                    if entry.name.startswith(prefix) and entry.name.endswith(".json"):
                        names.append(entry.name)
                        if len(names) > LIST_IDS_MAX:
                            raise StoreError("too many records in namespace listing")
        except OSError as exc:
            raise StoreError(f"cannot list store directory: {exc}") from exc
        return _ids_from_names(names, namespace)


