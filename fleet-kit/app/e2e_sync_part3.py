class WebDavBlobStore:
    """WebDAV store (Nextcloud, a NAS, any RFC 4918 server).

    The server only ever receives envelope JSON: ciphertext plus the
    routing metadata documented at the top of this module. HTTPS is
    required so basic-auth credentials never travel in plaintext;
    pass allow_http=True only for a trusted local test server.
    """

    def __init__(self, base_url: str, username: Optional[str] = None,
                 password: Optional[str] = None, timeout: float = 30.0,
                 allow_http: bool = False):
        import httpx  # lazy: only WebDAV users pay the import

        if not isinstance(base_url, str) or not base_url:
            raise SyncError("webdav base_url must be a non-empty string")
        if any(ord(c) < 0x20 or ord(c) == 0x7F or c.isspace() for c in base_url):
            raise SyncError("webdav base_url must not contain whitespace or controls")
        try:
            # urlparse/.hostname/.port raise raw ValueError on a bad
            # IPv6 literal or a non-numeric / out-of-range port.
            parsed_url = urlparse(base_url)
            scheme = parsed_url.scheme.lower()
            hostname = parsed_url.hostname
            port = parsed_url.port
        except ValueError as exc:
            raise SyncError("webdav base_url is not a valid URL") from exc
        if not hostname:
            raise SyncError("webdav base_url must include a valid host")
        if port is not None and not 1 <= port <= 65535:
            raise SyncError("webdav base_url port is out of range")
        if scheme != "https" and not (allow_http and scheme == "http"):
            raise SyncError(
                "webdav base_url must use https (pass allow_http=True "
                "only for a trusted local test server)"
            )
        for label, value in (("username", username), ("password", password)):
            if value is not None and not isinstance(value, str):
                raise SyncError(f"webdav {label} must be a string")
        # Bound before math.isfinite: isfinite(10**5000) raises raw
        # OverflowError converting the giant int to float.
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout <= 0
            or timeout > 3600
            or (isinstance(timeout, float) and not math.isfinite(timeout))
        ):
            raise SyncError("webdav timeout must be a positive number up to 3600")
        auth = (username, password) if username is not None else None
        try:
            # trust_env=False: never route envelope traffic (or the
            # WebDAV credentials) through a proxy from the environment.
            self._client = httpx.Client(
                base_url=base_url.rstrip("/") + "/", auth=auth, timeout=timeout,
                trust_env=False,
            )
        except (httpx.InvalidURL, ValueError, TypeError, OverflowError) as exc:
            raise SyncError("webdav base_url is not a valid URL") from exc

    def _request(self, method, name, **kwargs):
        import httpx

        try:
            resp = self._client.request(method, name, **kwargs)
        except httpx.HTTPError as exc:
            raise StoreError(f"webdav {method} {name} failed: {exc}") from exc
        return resp

    def put(self, namespace, record_id, envelope):
        name = _blob_name(namespace, record_id)
        resp = self._request("PUT", name, content=_envelope_bytes(envelope),
                             headers={"Content-Type": "application/json"})
        if resp.status_code not in (200, 201, 204):
            raise StoreError(f"webdav PUT {name} -> {resp.status_code}")

    def get(self, namespace, record_id):
        import httpx

        name = _blob_name(namespace, record_id)
        try:
            with self._client.stream("GET", name) as resp:
                if resp.status_code == 404:
                    raise RecordNotFoundError(f"no record {namespace}/{record_id}")
                if resp.status_code != 200:
                    raise StoreError(f"webdav GET {name} -> {resp.status_code}")
                chunks, total = [], 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > ENVELOPE_MAX_BYTES:
                        raise MalformedEnvelopeError(
                            f"webdav {name} exceeds the envelope size limit"
                        )
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise StoreError(f"webdav GET {name} failed: {exc}") from exc
        return _parse_envelope_bytes(b"".join(chunks), f"webdav {name}")

    def list_ids(self, namespace):
        import httpx

        _check_name(namespace, "namespace")
        # Minimal PROPFIND: Depth 1 on the collection, parse hrefs.
        # Stream with a byte cap: a hostile server must not make the
        # client allocate an unbounded body before any check.
        try:
            with self._client.stream(
                "PROPFIND", "", headers={"Depth": "1"},
                content=b'<?xml version="1.0"?><propfind xmlns="DAV:"><prop><displayname/></prop></propfind>',
            ) as resp:
                if resp.status_code not in (200, 207):
                    raise StoreError(f"webdav PROPFIND -> {resp.status_code}")
                chunks, total = [], 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > PROPFIND_MAX_BYTES:
                        raise StoreError("webdav PROPFIND response exceeds the size limit")
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise StoreError(f"webdav PROPFIND failed: {exc}") from exc
        text = b"".join(chunks).decode("utf-8", errors="replace")
        names = [
            href.rstrip("/").rsplit("/", 1)[-1]
            for href in re.findall(r"<[^:>]*:?href>([^<]+)</[^:>]*:?href>", text)
        ]
        if len(names) > LIST_IDS_MAX:
            raise StoreError("too many records in namespace listing")
        return _ids_from_names(names, namespace)


class SyncClient:
    """Push/pull one namespace over any BlobStore, last-writer-wins."""

    def __init__(self, store: BlobStore, passphrase: str, namespace: str,
                 salt: Optional[bytes] = None, iterations: int = KDF_ITERATIONS):
        _check_name(namespace, "namespace")
        _check_passphrase(passphrase)
        if store is None or not all(
            callable(getattr(store, method, None)) for method in ("get", "put")
        ):
            raise SyncError("store must provide get() and put()")
        self.store = store
        self.passphrase = passphrase
        self.namespace = namespace
        # One salt per sync space: every record in the namespace
        # derives the same key, so a second device only needs the
        # passphrase plus any one envelope to join.
        self.salt = new_salt() if salt is None else _check_salt(salt)
        self.iterations = _check_iterations(iterations)

    def _store_get(self, record_id: str):
        try:
            return self.store.get(self.namespace, record_id)
        except SyncError:
            raise
        except OSError as exc:
            raise StoreError(f"store get failed: {exc}") from exc

    def _store_put(self, record_id: str, envelope: dict) -> None:
        try:
            self.store.put(self.namespace, record_id, envelope)
        except SyncError:
            raise
        except OSError as exc:
            raise StoreError(f"store put failed: {exc}") from exc

    def push(self, record_id: str, payload: dict) -> dict:
        """Encrypt and store payload as the next version of record_id.

        The current remote envelope is authenticated (decrypted)
        before its version or KDF parameters are adopted; a forged or
        downgraded current envelope raises IntegrityError and nothing
        is written. Adopted iterations never drop below this client's
        configured floor. Concurrent writes are detected via
        compare_and_put where the store supports it, else via bounded
        verify-and-retry; after _PUSH_ATTEMPTS lost races this raises
        StoreError instead of silently overwriting.
        """
        _check_name(record_id, "record id")
        if not isinstance(payload, dict):
            raise SyncError("payload must be a JSON object (dict)")
        compare_and_put = getattr(self.store, "compare_and_put", None)
        if not callable(compare_and_put):
            compare_and_put = None
        for _attempt in range(_PUSH_ATTEMPTS):
            if _attempt:
                time.sleep(0.005 + secrets.randbelow(20) / 1000)
            missing = object()
            try:
                current = self._store_get(record_id)
            except RecordNotFoundError:
                current = missing
            if current is missing:
                next_version, salt, iterations, expected_ct = (
                    1, self.salt, self.iterations, None,
                )
            else:
                # Validate, then authenticate, before adopting anything.
                salt, _nonce, _ct = _validate_envelope(current)
                decrypt_record(
                    self.passphrase, current,
                    expect_namespace=self.namespace, expect_record_id=record_id,
                )
                next_version = current["ver"] + 1
                iterations = max(current["kdf"]["iter"], self.iterations)
                expected_ct = current["ct"]
            envelope = encrypt_record(
                self.passphrase, self.namespace, record_id, payload,
                version=next_version, salt=salt, iterations=iterations,
            )
            if compare_and_put is not None:
                try:
                    written = compare_and_put(
                        self.namespace, record_id, envelope, expected_ct
                    )
                except SyncError:
                    raise
                except OSError as exc:
                    raise StoreError(f"store compare_and_put failed: {exc}") from exc
                if written:
                    try:
                        stored = self._store_get(record_id)
                    except RecordNotFoundError:
                        continue
                    _validate_envelope(stored)
                    if stored["ct"] == envelope["ct"]:
                        return envelope
                continue  # lost a race: re-read, re-authenticate, retry
            # No CAS: confirm nothing changed since our read, write,
            # then verify the stored envelope is ours; retry bounded.
            try:
                again = self._store_get(record_id)
                unchanged = (
                    _validate_envelope(again) is not None
                    and again["ct"] == expected_ct
                )
            except RecordNotFoundError:
                unchanged = expected_ct is None
            if not unchanged:
                continue
            self._store_put(record_id, envelope)
            try:
                stored = self._store_get(record_id)
            except RecordNotFoundError:
                continue
            _validate_envelope(stored)
            if stored["ct"] == envelope["ct"]:
                return envelope
            # Someone else's write landed after ours; loop re-reads
            # and authenticates it before writing the next version.
        raise StoreError(
            f"push of {record_id} kept losing concurrent-write races "
            f"after {_PUSH_ATTEMPTS} attempts"
        )

    def pull(self, record_id: str) -> tuple:
        """Return (payload, version, updated_at) for record_id."""
        _check_name(record_id, "record id")
        envelope = self._store_get(record_id)
        payload = decrypt_record(
            self.passphrase, envelope,
            expect_namespace=self.namespace, expect_record_id=record_id,
        )
        return payload, envelope["ver"], envelope["ts"]

    def pull_if_newer(self, record_id: str, local_version: int,
                      local_ts: str = "", local_ct: str = "") -> Optional[tuple]:
        """Pull only when the remote (ver, ts, ct) beats the local tuple.

        The ct component is the deterministic tie-break for equal
        (ver, ts) divergent writes; pass the local envelope's ct for
        an exact comparison. The remote envelope is schema-validated
        before any comparison, and authenticated before its payload
        is returned.
        """
        _check_name(record_id, "record id")
        if not _is_int(local_version) or not 0 <= local_version <= _VERSION_MAX:
            raise SyncError("local_version must be a non-negative integer")
        if local_ts != "":
            _check_ts(local_ts, "local_ts")
        if not isinstance(local_ct, str):
            raise SyncError("local_ct must be a string")
        if local_ct:
            _b64d(local_ct, "local_ct", max_bytes=PAYLOAD_MAX_BYTES + 16)
        envelope = self._store_get(record_id)
        _validate_envelope(envelope)
        if envelope["ns"] != self.namespace or envelope["id"] != record_id:
            raise IntegrityError("envelope does not match the requested record")
        if (envelope["ver"], envelope["ts"], envelope["ct"]) <= (
            local_version, local_ts, local_ct
        ):
            return None
        payload = decrypt_record(
            self.passphrase, envelope,
            expect_namespace=self.namespace, expect_record_id=record_id,
        )
        return payload, envelope["ver"], envelope["ts"]
