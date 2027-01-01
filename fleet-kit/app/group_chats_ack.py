# --- auto-ack classification -------------------------------------------------
# Member listener scripts auto-ack every group message; rendered as full
# bubbles those acks bury the real conversation (2026-12-20 user report:
# one owner message, then a screen of "收到" bubbles). Acks are status,
# not content: the timeline flags them is_ack and the client renders a
# compact status line plus an "已接" footer on the original message.
# Exact-format whitelist only (anchored, length-capped): a substantive
# reply that merely starts with 收到 must never match. English ack forms
# are out of scope until one is observed verbatim; the durable fix is a
# structured ack marker from the scripts, regex is the legacy fallback.
_ACK_MAX_CHARS = 160
_ACK_NAME = r"\S{1,32}"
_ACK_TS = r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+ET"
_ACK_TAIL = (r"(?:实质处理随后跟上[。.])?\s*"
             r"(?:[—-]\s*" + _ACK_NAME + r"\s*)?[（(]自动\s*ack[）)]")
_ACK_PATTERNS = (
    # muse: 收到, muse 在线, 已接。实质处理随后跟上。— muse (自动ack)
    re.compile(r"^收到[,，]\s*" + _ACK_NAME + r"\s+在线[,，]\s*(?:已接|处理中)[。.]"
               + _ACK_TAIL + r"$"),
    # xuse: 收到, xuse 在线, 处理中。
    re.compile(r"^收到[,，]\s*" + _ACK_NAME + r"\s+在线[,，]\s*(?:已接|处理中)[。.]?$"),
    # owner-relayed: 收到 <ts> ET 群任务消息 gm-… (任务/群 gc-…), muse 在线, …
    re.compile(r"^收到\s+" + _ACK_TS + r"\s+群任务消息\s+gm-[\w-]+\s*"
               r"[（(]任务/群\s+gc-[\w-]+[）)][,，]\s*" + _ACK_NAME
               + r"\s+在线[,，]\s*(?:已接|处理中)[。.]" + _ACK_TAIL + r"$"),
    # 收到 guse <ts> ET ack entry gm-…
    re.compile(r"^收到\s+" + _ACK_NAME + r"\s+" + _ACK_TS
               + r"\s+ack entry\s+gm-[\w-]+$"),
)
# Cheap prefilter so timeline classification parses only candidate reply
# payloads (raw JSON may store Chinese escaped, hence both spellings).
_ACK_MARKERS = ("自动ack", "自动 ack", "在线", "ack entry")
_ACK_RAW_MARKERS = _ACK_MARKERS + tuple(
    json.dumps(m)[1:-1] for m in _ACK_MARKERS)


def is_ack_text(text):
    """True only for the exact auto-ack shapes above (full match)."""
    if not isinstance(text, str):
        return False
    t = text.strip()
    if not t or len(t) > _ACK_MAX_CHARS:
        return False
    return any(p.match(t) for p in _ACK_PATTERNS)


def _reply_is_ack(raw):
    """Classify a reply payload without parsing every payload: acks are
    short and carry a marker, so long marker-free payloads are substantive
    by construction (the length cap in is_ack_text)."""
    if not isinstance(raw, str):
        return is_ack_text(_message_text(db.parse_message_payload(raw)))
    # Every ack pattern carries 在线/ack entry; marker-free payloads
    # (any length) are substantive without parsing (B7 window parse).
    if not any(m in raw for m in _ACK_RAW_MARKERS):
        return False
    return is_ack_text(_message_text(db.parse_message_payload(raw)))


