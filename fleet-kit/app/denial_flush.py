"""Denial-summary flushing (main.py split, move-only).

denial_limiter, _write_summaries and _flush_denials moved
verbatim from app/main.py so routers (app/routers/ops.py) can
flush closed denial windows without importing main; main.py
re-exports all three, so the existing import/monkeypatch
surface (conftest reset, clock swaps, main._flush_denials) is
unchanged and still hits the same limiter instance.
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
