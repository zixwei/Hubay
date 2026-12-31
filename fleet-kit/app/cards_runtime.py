"""Cards wiring singletons (main.py split, shared helper).

Extracted verbatim from app/main.py so the health/tasks routers
and main.py share one _CARDS_HEALTH/_CARDS_CONFIRM pair instead
of each building its own: make_production is called exactly
once, here, with the same approvals service and logger name
main.py used. See docs/code-map.md.
"""
import logging

from app import approvals as approvals_service
from app import cards_wiring

logger = logging.getLogger("agent_fleet_hub")

# #e4rha2/#dr55ju production wiring singletons (cards_wiring).
_CARDS_HEALTH, _CARDS_CONFIRM = cards_wiring.make_production(
    approvals_service, logger)
