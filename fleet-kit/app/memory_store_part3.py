def revisions(auth, memory_id):
    row = _get_visible(auth, memory_id)
    revs = storage.list_memory_revisions(memory_id, auth["tenant_id"])
    if auth.get("agent_id") is not None and not _editable(auth, row):
        # Sharing the current version does not publish the private-era
        # draft history, and confirming a later version does not
        # publish the pending-era one: other agents only see revisions
        # that were shared AND active (confirmed) when snapshotted.
        revs = [r for r in revs
                if r["layer"] == "shared" and r.get("status") == "active"]
    return {"revisions": [
        {
            "version": r["version"], "layer": r["layer"],
            "status": r.get("status"),
            "category": r["category"], "title": r["title"],
            "content": r["content"], "source": r["source"],
            "editor_kind": r["editor_kind"],
            "editor_agent_id": r["editor_agent_id"],
            "valid_until": r["valid_until"],
            "created_at": r["created_at"],
        }
        for r in revs
    ]}


def rollback(auth, memory_id, version):
    row = _get_editable(auth, memory_id)
    rev = storage.get_memory_revision(memory_id, auth["tenant_id"], version)
    if rev is None:
        raise MemoryError_(404, "这个版本不存在")
    _snapshot(row, auth)
    fields = {
        "layer": rev["layer"], "category": rev["category"],
        "title": rev["title"], "content": rev["content"],
        "source": rev["source"], "valid_until": rev["valid_until"],
        "task_id": row["task_id"] if rev["layer"] == "ephemeral" else None,
        "version": row["version"] + 1, "updated_at": _now_iso(),
    }
    # Rollback is writing too: an agent rolling back into, out of,
    # or within the shared layer waits for the user's confirmation
    # again, exactly like an edit.
    pending = bool(
        auth.get("agent_id") is not None
        and (row["layer"] == "shared" or rev["layer"] == "shared"
             or row["status"] == "pending"))
    if pending:
        fields["status"] = "pending"
        fields["confirmed_by"] = None
        fields["confirmed_at"] = None
    stored = storage.update_memory_row(memory_id, auth["tenant_id"],
                                       fields)
    _journal(auth, memory_id, "rollback", row, stored,
             "pending" if pending else "effective",
             group_id=(_pending_group(auth, memory_id, row)
                       if pending else None))
    return public(stored)


MAX_IMPORT_ITEMS = 500


# Export writes one marker comment per entry carrying the fields a
# heading cannot (memory_id/layer/category/source/important/
# valid_until) as base64url JSON, escapes heading-shaped content
# lines with a leading backslash, and escapes title newlines -- so
# the markdown rendering
# re-imports verbatim instead of splitting on "##" lines that live
# inside an entry's content. Plain fleet markdown (no markers) still
# imports by level-1/2 headings, fence-aware: a "##" inside a code
# fence is content, not a new entry.
_ENTRY_MARKER_RE = re.compile(
    r"^<!-- octopus-memory-entry(?::v1:([A-Za-z0-9_-]+))? -->$")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_ESCAPED_HEADING_RE = re.compile(r"^\\+[ \t]*#{1,2} ")


def _escape_title(title):
    return (title.replace("\\", "\\\\")
            .replace("\r", "\\r").replace("\n", "\\n"))


def _unescape_title(title):
    return re.sub(r"\\(\\|n|r)",
                  lambda m: {"\\": "\\", "n": "\n", "r": "\r"}[m.group(1)],
                  title)


def _needs_escape(stripped):
    return (stripped.startswith(("# ", "## "))
            or _ESCAPED_HEADING_RE.match(stripped)
            or stripped.startswith("<!-- octopus-memory-entry")
            or re.match(r"^\\+[ \t]*<!-- octopus-memory-entry", stripped))


def _escape_content(content):
    return "\n".join(
        "\\" + line if _needs_escape(line.strip()) else line
        for line in content.splitlines())


def _unescape_line(line):
    if line.startswith("\\") and _needs_escape(line[1:].strip()):
        return line[1:]
    return line


def _split_markdown(text, default_title):
    """Split markdown into item dicts. Exported entries (marker +
    heading) round-trip verbatim; plain documents split on level-1/2
    headings outside code fences, content before the first heading
    keeping the document title."""
    entries = []
    title = default_title
    meta = {}
    marked = False
    awaiting_title = False
    buf = []
    fence = None  # (char, length) while inside a code fence

    def flush():
        body = "\n".join(buf).strip()
        if body:
            entries.append({"title": title, "content": body, **meta})

    for line in text.splitlines():
        stripped = line.strip()
        marker = _ENTRY_MARKER_RE.match(stripped)
        if marker:
            # A marker is an entry boundary even inside an unclosed
            # fence in the previous entry's content.
            flush()
            buf = []
            fence = None
            title = default_title
            meta = {}
            if marker.group(1):
                try:
                    decoded = json.loads(base64.urlsafe_b64decode(
                        marker.group(1) + "=" * (-len(marker.group(1)) % 4)))
                    if isinstance(decoded, dict):
                        meta = {k: decoded[k] for k in
                                ("memory_id", "tenant_id", "layer",
                                 "category", "source",
                                 "important", "valid_until")
                                if k in decoded}
                except (ValueError, UnicodeDecodeError):
                    meta = {}
            marked = True
            awaiting_title = True
            continue
        if fence is not None:
            buf.append(_unescape_line(line) if marked else line)
            close = _FENCE_RE.match(stripped)
            if (close and close.group(1)[0] == fence[0]
                    and len(close.group(1)) >= fence[1]
                    and not close.group(2).strip()):
                fence = None
            continue
        opened = _FENCE_RE.match(stripped)
        if opened and not (opened.group(1)[0] == "`"
                           and "`" in opened.group(2)):
            fence = (opened.group(1)[0], len(opened.group(1)))
            buf.append(line)
            continue
        if stripped.startswith("# ") or stripped.startswith("## "):
            if not awaiting_title:
                flush()
                meta = {}
                marked = False
            # Strip only the heading marker, so a title that itself
            # starts with "#" survives the round trip.
            heading = re.sub(r"^#{1,2}[ \t]+", "", stripped).strip()
            title = ((_unescape_title(heading) if marked else heading)
                     [:MAX_TITLE_CHARS] or default_title)
            awaiting_title = False
            buf = []
            continue
        buf.append(_unescape_line(line) if marked else line)
    flush()
    return entries


def import_memories(auth, body):
    """Bulk import: {"items": [{title, content, ...}, ...]} or
    {"markdown": "...", "title": "doc title"} (split on headings).
    Layer/category/source defaults apply to every item unless the
    item overrides them. Idempotent by memory_id when the item
    carries one (exports do, in items and in the markdown marker):
    it matches the existing visible row with that id in this tenant
    -- never another tenant's row, and a change to someone else's
    entry is refused by the same _editable rule as PATCH. An id
    that matches nothing creates a new entry under that id instead
    of falling back to the title key, so same-layer duplicate
    titles each survive an export -> empty-library re-import
    instead of collapsing onto the first row created. An id taken
    by a row this caller cannot match (foreign tenant, invisible,
    archived) creates under a fresh id; re-importing that same
    foreign file then matches the copy by its full field tuple
    and skips, so it converges instead of duplicating every time.
    Only items without an id fall back to the (layer, title) key.
    A matched
    entry is skipped only when every field (title/content/
    category/source/valid_until/important, plus layer when the
    item itself carries one) matches, and updated when any of them
    changed (old version goes to revisions), so re-importing the
    same file never duplicates and a field-only change is never
    silently dropped. Fields an item does not mention keep their
    existing values instead of being cleared. Per-item failures
    are reported, not fatal to the batch."""
    if not isinstance(body, dict):
        raise MemoryError_(400, "导入内容格式不对")
    layer = (body.get("layer") or "shared")
    if not isinstance(layer, str) or layer.strip().lower() not in LAYERS:
        raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
    layer = layer.strip().lower()
    items = body.get("items")
    if items is None and isinstance(body.get("markdown"), str):
        doc_title = _clean(body.get("title"), "标题", MAX_TITLE_CHARS) or "导入记忆"
        items = _split_markdown(body["markdown"], doc_title)
    if not isinstance(items, list) or not items:
        raise MemoryError_(400, "没有可导入的条目")
    if len(items) > MAX_IMPORT_ITEMS:
        raise MemoryError_(400, f"一次最多导入 {MAX_IMPORT_ITEMS} 条")
    existing = {}
    by_id = {}
    visible_rows = []
    for row in storage.list_memories(auth["tenant_id"]):
        if _visible(auth, row) and row["status"] != "archived":
            existing[(row["layer"], row["title"])] = row
            by_id[row["memory_id"]] = row
            visible_rows.append(row)

    def remember(entry, alias_id=None):
        # Refresh the snapshots so a duplicate later in the same
        # batch compares against the created/updated row, under both
        # its title key and its id (plus the file's id when the row
        # had to be created under a fresh one, see below).
        snap = {
            "layer": entry["layer"], "title": entry["title"],
            "content": entry["content"],
            "category": entry["category"],
            "source": entry["source"],
            "valid_until": entry["valid_until"],
            "important": 1 if entry["important"] else 0,
            "memory_id": entry["memory_id"],
            "author_agent_id": entry["author_agent_id"],
            "owner_agent_id": entry["owner_agent_id"],
            "status": entry["status"],
        }
        existing[(snap["layer"], snap["title"])] = snap
        by_id[snap["memory_id"]] = snap
        for pos, old in enumerate(visible_rows):
            if old["memory_id"] == snap["memory_id"]:
                visible_rows[pos] = snap
                break
        else:
            visible_rows.append(snap)
        if alias_id:
            by_id[alias_id] = snap
        return snap
    created = updated = skipped = 0
    errors = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append({"index": index, "error": "条目格式不对"})
            continue

        def pick(key, default=None):
            if key in item:
                return item[key], True
            if key in body:
                return body[key], True
            return default, False

        item_layer, _ = pick("layer", layer)
        category, has_category = pick("category", "")
        source, has_source = pick("source", "")
        important, has_important = pick("important", False)
        valid_until, has_valid_until = pick("valid_until")
        task_id, _ = pick("task_id")
        title = str(item.get("title") or "").strip()
        try:
            if (not isinstance(item_layer, str)
                    or item_layer.strip().lower() not in LAYERS):
                raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
            item_layer = item_layer.strip().lower()
            raw_id = item.get("memory_id")
            if raw_id is not None and not isinstance(raw_id, str):
                raise MemoryError_(400, "memory_id 格式不对")
            if has_important and not isinstance(important, bool):
                raise MemoryError_(400, "important 格式不对")
            memory_id = (raw_id.strip()
                         if isinstance(raw_id, str) and raw_id.strip()
                         else None)
            if memory_id is not None:
                if len(memory_id) > 128:
                    raise MemoryError_(400, "memory_id 太长")
                _check_secret_free(memory_id)
            # Id first: by_id only holds this tenant's visible,
            # non-archived rows, so a foreign or invisible id simply
            # matches nothing and creates (below) instead of leaking
            # or overwriting. No id -> (layer, title) fallback.
            prior = (by_id.get(memory_id) if memory_id is not None
                     else existing.get((item_layer, title)))
            if prior is not None:
                # Full-field comparison; unmentioned fields keep the
                # existing value, mentioned ones must match exactly
                # (normalized the way create/update store them).
                effective = {
                    "title": _clean(item.get("title"), "标题",
                                    MAX_TITLE_CHARS, required=True),
                    "content": _clean(item.get("content"), "内容",
                                      MAX_CONTENT_CHARS, required=True),
                    "category": (_clean(category, "分类", MAX_CATEGORY_CHARS)
                                 if has_category else prior["category"]),
                    "source": (_clean(source, "来源", MAX_SOURCE_CHARS)
                               if has_source else prior["source"]),
                    "valid_until": (_parse_iso(valid_until, "有效期")
                                    if has_valid_until
                                    else prior["valid_until"]),
                    "important": (bool(important) if has_important
                                  else bool(prior["important"])),
                }
                # Only a layer the item itself carries (export items
                # and marker meta do) may move a matched entry; a
                # batch-level default must not silently move e.g. a
                # private row matched by id into shared.
                if "layer" in item:
                    effective["layer"] = item_layer
                    effective["task_id"] = task_id
                if (effective["title"] == prior["title"]
                        and effective.get("layer", prior["layer"])
                        == prior["layer"]
                        and effective["content"] == prior["content"]
                        and effective["category"] == prior["category"]
                        and effective["source"] == prior["source"]
                        and effective["valid_until"] == prior["valid_until"]
                        and effective["important"] == bool(prior["important"])):
                    skipped += 1
                    continue
                if not _editable(auth, prior):
                    errors.append({"index": index, "title": title,
                                   "error": "同名条目是别人写的, 不能覆盖"})
                    continue
                entry = update(auth, prior["memory_id"], effective)
                old_key = (prior["layer"], prior["title"])
                remember(entry, alias_id=memory_id)
                # A rename/layer move must not leave the old title
                # key pointing at this row for later no-id items.
                if (old_key != (entry["layer"], entry["title"])
                        and existing.get(old_key, {}).get("memory_id")
                        == entry["memory_id"]):
                    del existing[old_key]
                updated += 1
            else:
                create_body = {
                    "layer": item_layer, "category": category,
                    "source": source, "title": item.get("title", ""),
                    "content": item.get("content", ""),
                    "important": important, "task_id": task_id,
                    "valid_until": valid_until,
                }
                twin = None
                try:
                    # Keep the exported id so restoring into an empty
                    # library preserves identity (and duplicate
                    # titles stay distinct rows).
                    entry = create(auth, create_body,
                                   _memory_id=memory_id)
                except sqlite3.IntegrityError:
                    # The id is already taken by a row this caller
                    # cannot match (another tenant's, an invisible or
                    # archived row). A previous import of this same
                    # foreign file already created a copy here under
                    # a fresh id, but the file-id -> fresh-id mapping
                    # is not stored, so match that copy by its full
                    # field tuple among visible rows (duplicate
                    # titles are told apart by the rest of the
                    # tuple): an exact hit is the same entry already
                    # imported, skip it instead of duplicating on
                    # every re-import. No exact hit: create under a
                    # fresh id, never overwriting or leaking the
                    # row that holds the id.
                    want = {
                        "layer": item_layer,
                        "title": _clean(item.get("title"), "标题",
                                        MAX_TITLE_CHARS, required=True),
                        "content": _clean(item.get("content"), "内容",
                                          MAX_CONTENT_CHARS,
                                          required=True),
                        "category": _clean(category, "分类",
                                           MAX_CATEGORY_CHARS),
                        "source": _clean(source, "来源", MAX_SOURCE_CHARS),
                        "valid_until": _parse_iso(valid_until, "有效期"),
                        "important": bool(important),
                    }
                    for row in visible_rows:
                        if (row["layer"] == want["layer"]
                                and row["title"] == want["title"]
                                and row["content"] == want["content"]
                                and row["category"] == want["category"]
                                and row["source"] == want["source"]
                                and row["valid_until"]
                                == want["valid_until"]
                                and bool(row["important"])
                                == want["important"]):
                            twin = row
                            break
                    entry = None if twin is not None else create(
                        auth, create_body)
                if twin is not None:
                    by_id[memory_id] = twin
                    skipped += 1
                else:
                    remember(entry, alias_id=memory_id)
                    created += 1
        except MemoryError_ as exc:
            errors.append({"index": index, "title": title, "error": str(exc)})
    return {"created": created, "updated": updated, "skipped": skipped,
            "errors": errors, "total": len(items)}


def export_memories(auth, layer=None):
    """Everything the caller can see, as import-shaped items plus a
    markdown rendering. Both forms round-trip without loss and
    carry each entry's memory_id (items field / marker meta), so
    duplicate titles stay distinct on re-import: the markdown
    marker holds the non-heading fields, escapes heading-shaped
    content lines and title newlines, and re-imports verbatim
    (see _split_markdown)."""
    result = list_memories(auth, layer=layer, include_archived=True)
    # #a132nv: stamp the exporting tenant top-level, per item, and in
    # the markdown marker meta, so import can refuse this package in
    # any other tenant in whichever shape it is carried over.
    items = [{
        "memory_id": m["memory_id"], "tenant_id": auth["tenant_id"],
        "layer": m["layer"], "category": m["category"],
        "title": m["title"], "content": m["content"],
        "source": m["source"], "important": m["important"],
        "valid_until": m["valid_until"],
    } for m in result["memories"]]
    lines = []
    for m in result["memories"]:
        meta = {k: m[k] for k in ("memory_id", "layer", "category",
                                  "source", "important", "valid_until")}
        meta["tenant_id"] = auth["tenant_id"]
        encoded = base64.urlsafe_b64encode(
            json.dumps(meta, ensure_ascii=False).encode()).decode()
        lines.append(f"<!-- octopus-memory-entry:v1:{encoded.rstrip('=')} -->")
        lines.append(f"## {_escape_title(m['title'])}")
        lines.append("")
        lines.append(_escape_content(m["content"]))
        lines.append("")
    return {"tenant_id": auth["tenant_id"], "items": items,
            "markdown": "\n".join(lines), "total": len(items)}
