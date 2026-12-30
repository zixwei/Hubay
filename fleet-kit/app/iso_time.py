"""ISO timestamp parsing (main.py split, move-only).

_parse_iso_ts moved verbatim from app/main.py: shared by main.py
(subscription expiry checks) and app/routers/webhooks.py (webhook
key validity window). See docs/code-map.md.
"""
from datetime import datetime, timezone


def _parse_iso_ts(value):
    """Parse an ISO timestamp; a trailing Z becomes +00:00; None on failure."""
    if not value:
        return None
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None
