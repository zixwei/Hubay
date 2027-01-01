# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardClaimMixin:
    def claimable(self):
        with self._lock:
            return sorted(
                (t for t in self.tasks.values()
                 if t.status == TaskStatus.OPEN and not t.unresolved
                 and not self._unresolved_blocker(t)
                 and all(self._dep_done(d) for d in t.depends_on)),
                key=lambda t: (-t.priority, t.id))

    def _release_blocker(self, t):
        """堵版: an unfinished blocking-release card of higher priority
        blocks claiming lower-priority cards (coordinator dispatches by
        堵版, not pure first-come)."""
        for o in self.tasks.values():
            if o.id != t.id and o.blocking_release and o.priority > t.priority \
                    and o.status not in (TaskStatus.DONE, TaskStatus.VOID):
                return o
        return None

    # ---------- 2. claim + lease ----------
    def claim(self, task_id, role, lease: Optional[timedelta] = None,
              expected_version: Optional[int] = None, restatement="",
              instruction_version: Optional[int] = None) -> str:
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            if expected_version is not None and t.version != expected_version:
                raise FleetError(f"{task_id} changed since read; someone claimed first, back off")
            if t.claim_frozen:
                raise FleetError(f"{task_id} claim frozen (stocktake in progress); retry shortly")
            pending_q = self._unresolved_blocker(t)
            if pending_q:
                raise FleetError(
                    f"{task_id} has unresolved question {pending_q}; "
                    "claim refused until it is resolved")
            if role in t.reassigned_from:
                raise FleetError(
                    f"{role} was reassigned away from {task_id} after the ACK "
                    "ladder; claim refused (409), snapshot kept for audit")
            if t.status == TaskStatus.PENDING_HANDOFF:
                # G-20: a 待接手 card is claimed (ACK) only by its designated
                # next holder; anyone else gets a conflict, not the card.
                if role != t.assignee:
                    raise FleetError(
                        f"{task_id} is pending_handoff （待接手） for {t.assignee}; "
                        f"{role} may not claim it")
            elif t.status != TaskStatus.OPEN:
                raise FleetError(
                    f"{task_id} is {t.status.value} ({TASK_STATUS_LABELS[t.status]}), "
                    f"already claimed by {t.holder}" if t.holder else
                    f"{task_id} is {t.status.value} ({TASK_STATUS_LABELS[t.status]}), not open （等人接）")
            missing = [d for d in t.depends_on if not self._dep_done(d)]
            if missing:
                raise FleetError(f"{task_id} has unfinished deps {missing}")
            if t.unresolved:
                raise FleetError(f"{task_id} has unresolved items {t.unresolved}; "
                                 "resolve or give a default before claiming")
            blocker = self._release_blocker(t)
            if blocker is not None:
                raise FleetError(f"{task_id} blocked by 堵版 card {blocker.id} "
                                 f"(priority {blocker.priority} > {t.priority})")
            if instruction_version is not None \
                    and instruction_version != t.instruction_version:
                raise FleetError(f"{task_id} instruction is v{t.instruction_version}, "
                                 f"claimer read v{instruction_version}; re-read the card")
            lease = LEASE_DEFAULT if lease is None else lease
            if lease <= timedelta(0):
                raise FleetError("lease must be positive")
            if lease > LEASE_MAX:
                raise FleetError("lease longer than 4h")
            aid = f"{t.id}#{len(t.attempts) + 1}"   # attempt numbers only grow
            now = self.clock()
            t.attempts.append(Attempt(aid, role, now))
            t.status, t.holder, t.current_attempt = TaskStatus.CLAIMED, role, aid
            t.assignee = None
            t.handoff_at, t.handoff_from, t.ack_stage = None, None, 0
            t.claimed_instruction_version = t.instruction_version
            t.restatement = restatement or ""
            t.lease_length, t.lease_expires = lease, now + lease
            self._event(t, role, "claim", aid)
            self._set_status(role, AgentStatus.WORKING, aid, t.lease_expires, "claimed")
            return aid

    def release(self, attempt_id, role, reason="") -> None:
        with self._lock:
            t = self._require_current(attempt_id, role)
            _, a = self._attempt(attempt_id)
            a.status, a.ended_at, a.note = AttemptStatus.RELEASED, self.clock(), reason
            self._reopen(t)
            self._event(t, role, "release", attempt_id, reason)
            self._set_status(role, AgentStatus.IDLE)

    # ---------- 1. heartbeat + status ----------
    def heartbeat(self, role, status: AgentStatus, attempt_id=None, progress="") -> Heartbeat:
        with self._lock:
            role = self._norm(role)
            status = AgentStatus(status)
            if status == AgentStatus.LOST:
                raise FleetError("'lost' can only be set by others (sweep)")
            lease = None
            if attempt_id:
                t = self._require_current(attempt_id, role)
                if t.lease_expires and self.clock() > t.lease_expires:
                    raise FleetError(f"lease on {attempt_id} already expired; re-read the board")
                # Only WORKING / BLOCKED heartbeats renew the lease.
                # IDLE / DONE release the work session (lease=None on
                # the heartbeat row); the card lease itself is the
                # task's, untouched here.
                if status in (AgentStatus.WORKING, AgentStatus.BLOCKED):
                    t.lease_expires = self.clock() + (t.lease_length or LEASE_DEFAULT)
                    lease = t.lease_expires
                if t.status == TaskStatus.CLAIMED and status == AgentStatus.WORKING:
                    t.status = TaskStatus.IN_PROGRESS
                if status == AgentStatus.BLOCKED:
                    t.status = TaskStatus.BLOCKED
                t.version += 1
            elif status == AgentStatus.BLOCKED:
                raise FleetError("blocked heartbeats must carry an attempt id")
            elif status == AgentStatus.WORKING and progress != OWNER_TASK_PROGRESS:
                # Working without a card is only the generic main-chat
                # busy sync (owner dispatched in the member's own
                # chat): exact generic label, no content. It starts /
                # renews a work-session lease (below). Anything else
                # must carry its attempt id.
                raise FleetError(
                    "working heartbeats must carry an attempt id "
                    f"(or progress={OWNER_TASK_PROGRESS!r} for main-chat busy)")
            if status == AgentStatus.WORKING and not attempt_id:
                # Work-session lease: off-board work auto-busy. Each
                # accepted working beat renews; expiry reads unknown,
                # never idle (views enforce that half).
                lease = self.clock() + WORK_SESSION_LEASE
            hb = Heartbeat(role, status, attempt_id, self.clock(), lease,
                           progress, generation=self._next_generation(role))
            self.status_table[role] = hb
            return hb

    def overdue_heartbeats(self):
        """Lease holders past the 30-min heartbeat gap (warning; not lost until lease expiry)."""
        with self._lock:
            now = self.clock()
            return [r for r, hb in self.status_table.items()
                    if hb.status in (AgentStatus.WORKING, AgentStatus.BLOCKED)
                    and hb.at is not None
                    and now - hb.at > HEARTBEAT_MAX_GAP]

    def _ack_ladder(self, t, actor, now, out):
        """N3 ACK ladder for one pending_handoff card. Stages are
        monotonic and each fires once (idempotent under repeat sweep):
        10m remind, 20m heartbeat check (online: urge; lost/absent:
        pre-reassign), 30m reassign down the roster chain. Payment /
        R-01 cards are never auto-reassigned: blocked + Q instead.
        Chain end: Q to the lead, card stays pending_handoff."""
        if t.handoff_at is None:
            t.handoff_at = now  # legacy card: ladder clock starts now
            return
        elapsed = now - t.handoff_at
        if elapsed >= HANDOFF_REMIND_AFTER and t.ack_stage < 1:
            t.ack_stage = 1
            self._event(t, actor, "handoff_remind", t.id,
                        f"no ACK from {t.assignee} after 10m; reminded")
            out["reminded"].append(t.id)
        if elapsed >= HANDOFF_CHECK_AFTER and t.ack_stage < 2:
            t.ack_stage = 2
            hb = self.status_table.get(t.assignee) if t.assignee else None
            online = bool(hb and hb.at is not None
                          and now - hb.at <= HEARTBEAT_MAX_GAP
                          and hb.status != AgentStatus.LOST)
            self._event(t, actor, "handoff_check", t.id,
                        f"{t.assignee} {'online, urged' if online else 'lost/absent, pre-reassign'} after 20m")
            out["checked"].append(t.id)
        if elapsed >= HANDOFF_REASSIGN_AFTER and t.ack_stage < 3:
            t.ack_stage = 3
            if t.category in ("payment", "r01"):
                resolver = LEAD_ROLE if t.category == "payment" else USER_ROLE
                qid = self._block_with_question(
                    t, actor, t.attempts[-1].id if t.attempts else f"{t.id}#0",
                    f"{t.category} card {t.id} handoff to {t.assignee} "
                    "unACKed 30m; never auto-reassigned, human decides",
                    resolver)
                self._event(t, actor, "handoff_reassign", t.id,
                            f"{t.category} -> blocked + {qid} -> {resolver}")
                out["blocked"].append(t.id)
                return
            nxt = None
            chain = self.roster
            start = chain.index(t.assignee) + 1 if t.assignee in chain else 0
            for cand in chain[start:] + chain[:start]:
                if cand == t.assignee or cand in t.reassigned_from:
                    continue
                hb = self.status_table.get(cand)
                if hb and hb.status == AgentStatus.LOST:
                    continue
                nxt = cand
                break
            if nxt is None:
                qid = self._block_with_question(
                    t, actor, t.attempts[-1].id if t.attempts else f"{t.id}#0",
                    f"handoff chain exhausted for {t.id} "
                    f"(last assignee {t.assignee}); lead decides",
                    LEAD_ROLE)
                self._event(t, actor, "handoff_reassign", t.id,
                            f"chain exhausted -> blocked + {qid} -> {LEAD_ROLE}")
                out["blocked"].append(t.id)
                return
            old = t.assignee
            t.reassigned_from.append(old)
            t.assignee, t.handoff_from = nxt, old
            t.handoff_at, t.ack_stage = now, 0
            self._event(t, actor, "handoff_reassign", t.id,
                        f"{old} no ACK 30m -> {nxt} (roster chain); "
                        f"{old} claim now refused")
            out["reassigned"].append((t.id, old, nxt))

    def sweep(self, actor="sweeper") -> dict:
        """Lazy check run by any agent on wake (or a no-AI scheduled
        script). Order is fixed (N3): (1) ACK ladder exclusively owns
        pending_handoff cards (no lease, never the expiry path);
        (2) lease expiry for the rest (N4 branch inside); (3) due
        question defaults (N1) and irreversible expiry escalation."""
        with self._lock:
            now = self.clock()
            out = {"lost": [], "defaulted": [], "reminded": [],
                   "checked": [], "reassigned": [], "blocked": [],
                   "escalated_questions": []}
            for t in list(self.tasks.values()):
                if t.status == TaskStatus.PENDING_HANDOFF:
                    self._ack_ladder(t, actor, now, out)
            for t in list(self.tasks.values()):
                if t.status == TaskStatus.PENDING_HANDOFF:
                    continue
                if t.current_attempt and t.lease_expires and now > t.lease_expires:
                    out["lost"].append((t.holder, t.current_attempt))
                    qid = self._expire_attempt(t, actor, "mark_lost_and_return")
                    if qid:
                        out["blocked"].append(t.id)
            for q in list(self.questions.values()):
                if q.resolution:
                    continue
                if (q.reversible and q.default_option
                        and q.default_at and now >= q.default_at):
                    self.resolve_question(q.id, q.default_option, actor, _default=True)
                    out["defaulted"].append(q.id)
                elif (not q.reversible and q.expires_at
                        and now >= q.expires_at and not q.escalated):
                    # N1: irreversible questions never default-execute;
                    # expiry only escalates (once) and keeps blocking.
                    q.escalated = True
                    task_id = q.attempt_id.partition("#")[0]
                    origin = self.tasks.get(task_id)
                    if origin is not None:
                        self._event(origin, actor, "question_escalate", q.id,
                                    f"irreversible {q.id} expired unresolved; "
                                    f"escalated to {q.resolver}, still blocking")
                    out["escalated_questions"].append(q.id)
            return out

    # ---------- delivery / review ----------
