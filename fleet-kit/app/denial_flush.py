"""Denial summary flushing (main.py split, move-only).

Extracted verbatim from app/main.py so routers/ops.py can flush
closed denial windows without importing main: the process-wide
denial_limiter plus _write_summaries/_flush_denials. main.py
re-exports all three names; tests mutate main.denial_limiter
attributes (reset/clock) on the same shared object, so the
monkeypatch surface is unchanged. See docs/code-map.md.
"""
import logging

from app import config
from app import observability as audit
from app.observability.denials import DenialLimiter

logger = logging.getLogger("agent_fleet_hub")


# Flood protection: only the first few denials per source/principal and
# window get their own entry; the rest are counted into summaries. See
# app/observability/denials.py for the bound.
denial_limiter = DenialLimiter(
    window_seconds=config.DENIAL_WINDOW_SECONDS,
    per_source=config.DENIAL_PER_SOURCE,
    per_principal=config.DENIAL_PER_PRINCIPAL,
    max_sources=config.DENIAL_MAX_SOURCES,
    max_individual=config.DENIAL_MAX_INDIVIDUAL,
)


def _write_summaries(summaries: list) -> None:
    for s in summaries:
        audit.record(s["actor"], "request.denied.summary", s["target"], s["detail"])


def _flush_denials(force: bool = False) -> None:
    try:
        _write_summaries(denial_limiter.flush(force=force))
    except Exception:
        logger.exception("failed to write denial summaries")
