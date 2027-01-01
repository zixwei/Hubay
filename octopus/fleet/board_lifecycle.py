# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardLifecycleMixin:
    def handoff(self, task_id, role, to, snapshot_fields=None, note="") -> Task:
        """Hand the card to a designated next holder: status becomes
        pending_handoff （待接手）, only `to` may claim (ACK) it. The handoff
        snapshot （目标/验收标准/已完成/卡点/下一步） must be on the card:
        goal, acceptance and next_steps are required after merging any
        fields passed here. The current attempt is released, kept in the
        attempt record; the lease ends."""
        with self._lock:
            role, to = self._norm(role), self._norm(to)
            if not to:
                raise FleetError("handoff needs a designated next holder")
            t = self._task(task_id)
            self.check_transition(t, TaskStatus.PENDING_HANDOFF)
            if t.holder is not None and role not in {t.holder, self._norm(t.dispatcher)}:
                raise FleetError(f"only the holder ({t.holder}) or dispatcher may hand off {task_id}")
            if t.holder is None and t.dispatcher is not None and role != self._norm(t.dispatcher):
                raise FleetError(f"only the dispatcher ({t.dispatcher}) may assign {task_id}")
            if snapshot_fields:
                fields = {k: v for k, v in snapshot_fields.items() if v is not None}
                if fields:
                    if t.current_attempt and t.holder == role:
                        self.update_snapshot(t.current_attempt, role, **fields)
                    else:
                        allowed = {f.name for f in dc_fields(Snapshot)} - {
                            "updated_at", "updated_by", "attempt_id"}
                        for k, v in fields.items():
                            if k not in allowed:
                                raise FleetError(f"unknown snapshot field {k}")
                            setattr(t.snapshot, k, v)
                        t.snapshot.updated_at = self.clock()
                        t.snapshot.updated_by = role
            s = t.snapshot
            missing = [name for name, val in
                       (("goal （目标）", s.goal), ("acceptance （验收标准）", s.acceptance),
                        ("next_steps （下一步）", s.next_steps)) if not val]
            if missing:
                raise FleetError("handoff snapshot incomplete, missing: " + ", ".join(missing))
            if t.current_attempt:
                _, a = self._attempt(t.current_attempt)
                if a.status == AttemptStatus.ACTIVE:
                    a.status, a.ended_at = AttemptStatus.RELEASED, self.clock()
                    a.note = note or f"handoff to {to}"
            if to in t.reassigned_from:
                t.reassigned_from.remove(to)
            t.status, t.assignee = TaskStatus.PENDING_HANDOFF, to
            t.holder, t.current_attempt, t.lease_expires = None, None, None
            t.handoff_at, t.handoff_from, t.ack_stage = self.clock(), role, 0
            self._event(t, role, "handoff", t.id, f"-> {to}" + (f": {note}" if note else ""))
            self._set_status(role, AgentStatus.IDLE)
            return t

    def _end_attempt(self, t, status, note=""):
        if t.current_attempt:
            _, a = self._attempt(t.current_attempt)
            if a.status == AttemptStatus.ACTIVE:
                a.status, a.ended_at, a.note = status, self.clock(), note or a.note

    def suspend(self, task_id, role, reason="") -> Task:
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            self.check_transition(t, TaskStatus.SUSPENDED)
            if role not in {t.holder, self._norm(t.dispatcher), self._norm(t.reviewer)} \
                    and not (t.dispatcher is None and t.reviewer is None):
                raise FleetError(f"only holder/dispatcher/reviewer may suspend {task_id}")
            self._end_attempt(t, AttemptStatus.RELEASED, reason or "suspended")
            t.status, t.holder, t.current_attempt, t.lease_expires = \
                TaskStatus.SUSPENDED, None, None, None
            t.assignee = None
            self._event(t, role, "suspend", t.id, reason)
            return t

    def resume(self, task_id, role) -> Task:
        """挂起 -> 待领 (attempt record and snapshot kept)."""
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            if t.status != TaskStatus.SUSPENDED:
                self.check_transition(t, TaskStatus.OPEN)  # raises with the table
                raise FleetError(f"{task_id} is {t.status.value}, not suspended （先放一放）")
            # S-F3: mirror suspend's guard; an unrelated agent must not
            # resurrect a dispatcher-suspended card.
            if role not in {self._norm(t.dispatcher), self._norm(t.reviewer)} \
                    and not (t.dispatcher is None and t.reviewer is None):
                raise FleetError(f"only dispatcher/reviewer may resume {task_id}")
            blocker = self._unresolved_blocker(t)
            if blocker:
                t.status = TaskStatus.BLOCKED
                t.snapshot.blocker = blocker
            else:
                t.status = TaskStatus.OPEN
            self._event(t, role, "resume", t.id)
            return t

    def void(self, task_id, role, reason="", actor=None) -> Task:
        """Void allowlist: TASK_TRANSITIONS states that may move to VOID
        (open/pending_handoff/claimed/in_progress/blocked/in_review/
        suspended). DONE/VOID are terminal and refused, not idempotent.
        Dispatcher/reviewer keep the original path. LEAD_ROLE (mapped
        server-side only, fleet.transition) may void a card it does not
        hold -- the dispatcher == holder + reviewer unavailable
        deadlock -- with a required reason; the event records
        actor/role/reason/prev_state. The holder never voids its own
        card, lead included."""
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            self.check_transition(t, TaskStatus.VOID)
            prev_state = t.status.value
            if role == LEAD_ROLE:
                if t.holder is not None and self._norm(actor) == t.holder:
                    raise FleetError(
                        "executor may not void own task; lead holder included")
                if not (reason or "").strip():
                    raise FleetError("lead void requires a reason")
                detail = (f"actor={self._norm(actor) or LEAD_ROLE} role={LEAD_ROLE} "
                          f"prev_state={prev_state} reason={reason.strip()}")
            else:
                if not self._can_close(t, role) and role != t.holder:
                    raise FleetError(f"only dispatcher/reviewer may void {task_id}")
                if role == t.holder and (t.dispatcher or t.reviewer):
                    raise FleetError("executor may not void own task; dispatcher/reviewer decides")
                detail = reason
            self._end_attempt(t, AttemptStatus.RELEASED, reason or "void")
            t.status, t.holder, t.current_attempt, t.lease_expires = \
                TaskStatus.VOID, None, None, None
            t.assignee = None
            self._event(t, role, "void", t.id, detail)
            return t

    def transition(self, task_id, target, role, reason="") -> Task:
        """Generic validated move for the states that have no dedicated
        verb endpoint. Claim/deliver/complete keep their own guards and
        are refused here so nobody bypasses them."""
        with self._lock:
            target = TaskStatus(target)
            t = self._task(task_id)
            self.check_transition(t, target)
            if target == TaskStatus.SUSPENDED:
                return self.suspend(task_id, role, reason)
            if target == TaskStatus.VOID:
                return self.void(task_id, role, reason)
            if target == TaskStatus.OPEN and t.status == TaskStatus.SUSPENDED:
                return self.resume(task_id, role)
            if target == TaskStatus.OPEN and t.status == TaskStatus.PENDING_HANDOFF:
                role = self._norm(role)
                if t.dispatcher is not None and role != self._norm(t.dispatcher):
                    raise FleetError("only the dispatcher may unassign a pending_handoff card")
                blocker = self._unresolved_blocker(t)
                t.assignee = None
                if blocker:
                    t.status = TaskStatus.BLOCKED
                    t.snapshot.blocker = blocker
                    t.handoff_at, t.ack_stage = None, 0
                else:
                    t.status = TaskStatus.OPEN
                self._event(t, role, "release", t.id, reason or "unassigned")
                return t
            raise FleetError(
                f"use the dedicated endpoint for {t.status.value} -> {target.value} "
                "(claim / heartbeat / deliver / complete / handoff)")

    def return_expired(self, task_id, role) -> bool:
        """租约过期退回待领: any agent may return an expired lease (G-36).
        Attempt record and snapshot are kept. True if this call (or an
        earlier sweep) returned it; False/raise if the lease is live."""
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            if t.status == TaskStatus.OPEN and t.attempts and \
                    t.attempts[-1].status == AttemptStatus.EXPIRED:
                return True  # sweep already returned it
            if t.status == TaskStatus.BLOCKED and t.category in ("payment", "r01") \
                    and t.attempts and t.attempts[-1].status == AttemptStatus.EXPIRED:
                return True  # sweep already blocked it + Q (N4)
            if not t.current_attempt or not t.lease_expires:
                raise FleetError(f"{task_id} holds no lease to return")
            if self.clock() <= t.lease_expires:
                raise FleetError(
                    f"lease on {task_id} is live until {t.lease_expires.isoformat()}; "
                    "not returnable yet")
            if t.category not in ("payment", "r01"):
                self.check_transition(t, TaskStatus.OPEN)
            self._expire_attempt(t, role, "return_expired")
            return True

    # ---------- 3. handoff snapshot ----------
    def update_snapshot(self, attempt_id, role, **fields) -> Snapshot:
        with self._lock:
            t = self._require_current(attempt_id, role)
            allowed = {f.name for f in dc_fields(Snapshot)} - {"updated_at", "updated_by", "attempt_id"}
            new = dc_replace(t.snapshot, acceptance=list(t.snapshot.acceptance), done=list(t.snapshot.done),
                             failed=list(t.snapshot.failed), decisions=list(t.snapshot.decisions),
                             next_steps=list(t.snapshot.next_steps), cautions=list(t.snapshot.cautions))
            for k, v in fields.items():
                if k not in allowed:
                    raise FleetError(f"unknown snapshot field {k}")
                setattr(new, k, v)
            new.updated_at, new.updated_by, new.attempt_id = self.clock(), role, attempt_id
            body = self._snapshot_lines(new)
            if body > SNAPSHOT_MAX_LINES:
                raise FleetError(f"snapshot is {body} lines; keep it within {SNAPSHOT_MAX_LINES}")
            t.snapshot = new   # overwrite as a whole
            t.version += 1
            return new

    def handoff_view(self, task_id) -> str:
        """What a replacement reads instead of the full Crosswalk history."""
        return render_task_card(self._task(task_id))

    # ---------- 4. blocked handling ----------
