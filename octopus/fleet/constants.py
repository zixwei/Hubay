from datetime import timedelta

LEASE_DEFAULT = timedelta(minutes=60)      # renewed to now+lease on every heartbeat
LEASE_MAX = timedelta(hours=4)             # longest lease a claimer may declare
HEARTBEAT_MAX_GAP = timedelta(minutes=30)  # lease holders must beat at least this often
# Work-session lease (2026-12-30): off-board work (Muse Network
# dispatch, PR work) has no card attempt, so a working heartbeat
# itself is the lease: start/renew on every accepted working beat,
# released by an explicit idle/done beat, and on expiry the member
# is UNKNOWN -- never idle. Keepalive (last_seen) only proves the
# watcher process lives; it must not renew or clear this lease.
WORK_SESSION_LEASE = timedelta(minutes=15)
BREAKER_SAME_METHOD = 2                    # same method tag fails 2x -> banned, switch route
BREAKER_TASK_ATTEMPTS = 3                  # 3 failed attempts -> task blocked, escalate to lead
SNAPSHOT_MAX_LINES = 20
QUESTION_DEFAULT_AFTER = timedelta(hours=24)  # reversible questions only
QUESTION_EXPIRES_AFTER = timedelta(hours=24)  # every Q carries an expiry (N1)
# Taskflow step 1 (direction v3 N3/N4): handoff ACK ladder + categories.
HANDOFF_REMIND_AFTER = timedelta(minutes=10)   # 再提醒
HANDOFF_CHECK_AFTER = timedelta(minutes=20)    # 查心跳分流
HANDOFF_REASSIGN_AFTER = timedelta(minutes=30) # 改派 / 卡住+Q
TASK_CATEGORIES = ("", "payment", "r01")       # "" = ordinary card
# Keyword tripwires (N4): an unmarked card whose title/instruction hits
# these is refused until the creator marks a category or explicitly
# confirms it is ordinary. Narrow on purpose: a false trip costs one
# confirm, a miss silently reopens a payment card to the pool.
PAYMENT_KEYWORDS = ("花钱", "付款", "绑卡", "订阅", "下单", "支付", "充值",
                    "转账", "提现", "退款", "续费", "购买", "收费",
                    "payment", "subscribe", "subscription", "checkout",
                    "invoice", "billing", "refund",
                    "purchase", "bind card")
R01_KEYWORDS = ("合 main", "合并到 main", "merge main", "对外发布",
                "公开发帖", "删数据", "删除数据", "delete data",
                "force-push", "force push")
# Generic main-chat busy label: owner dispatched in the member's own
# chat, Hubay shows busy with this exact label only, never content.
# Working heartbeat without an attempt is allowed only with it.
OWNER_TASK_PROGRESS = "处理主人任务"
LEAD_ROLE = "lead"
USER_ROLE = "user"
OWNER_ROLE = "owner"
# Principal tokens name a kind of caller, never an agent: an agent whose
# id equals one of these must not inherit that principal's authority
# (F1). They are reserved at agent-id creation/redeem, and role_of
# namespaces a legacy agent carrying one as "agent:<id>".
PRINCIPAL_TOKENS = (USER_ROLE, OWNER_ROLE, LEAD_ROLE, "sweeper")
RESERVED_AGENT_IDS = ("console", "orchestrator", "worker") + PRINCIPAL_TOKENS

__all__ = [n for n in dir() if n.isupper()]
