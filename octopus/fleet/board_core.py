# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardCoreMixin:
    def __init__(self, clock: Callable[[], datetime] = _now,
                 on_event: Optional[Callable[[Event], None]] = None,
                 roster=()):
        self.clock = clock
        # 替补链 (N3): ordered member roles for handoff reassign; muse
        # must be in the chain (fleet rule) -- enforced by the wiring
        # that supplies it, the Board only walks it in order. Empty =
        # chain end immediately (Q to lead), never a guessed member.
        self.roster = [self._norm(r) for r in roster if isinstance(r, str) and r.strip()]
        self.tasks = {}
        self.status_table = {}   # one row per role, overwritten (never Crosswalk)
        self.questions = {}
        self.cards = {}
        self._lock = threading.RLock()
        self._q_seq = 0
        self._a_seq = 0
        self.on_event = on_event   # route to wake.event_wake_targets

    # ---------- helpers ----------
    def _event(self, task, role, verb, ref, detail=""):
        ev = Event(self.clock(), role, verb, ref, detail)
        if task is not None:
            task.events.append(ev)
            task.version += 1
        if self.on_event:
            self.on_event(ev)
        return ev

    def _norm(self, role):
        # F5r: roles are dict keys / trust comparisons; clean first so
        # a surrogate role can neither freeze saves nor slip a match.
        return clean_surrogates(role).strip().lower() \
            if isinstance(role, str) else role

    def _snapshot_lines(self, snapshot) -> int:
        return len(render_snapshot(snapshot).splitlines()) - 1  # minus header

    def _trim_snapshot(self, snapshot) -> None:
        # Enforce the 20-line cap on internal appends: drop the oldest
        # entries from the longest list until the rendered snapshot fits.
        # Latest entries are kept; nothing here raises.
        while self._snapshot_lines(snapshot) > SNAPSHOT_MAX_LINES:
            lists = [snapshot.failed, snapshot.decisions, snapshot.done, snapshot.next_steps]
            longest = max(lists, key=len)
            if not longest:
                break
            longest.pop(0)

    def _task(self, task_id) -> Task:
        task_id = clean_surrogates(task_id)
        t = self.tasks.get(task_id)
        if not t:
            raise FleetError(f"unknown task {task_id}")
        return t

    def _attempt(self, attempt_id):
        attempt_id = clean_surrogates(attempt_id)
        task_id, _ = parse_attempt(attempt_id)
        t = self._task(task_id)
        for a in t.attempts:
            if a.id == attempt_id:
                return t, a
        raise FleetError(f"unknown attempt {attempt_id}")

    def _require_current(self, attempt_id, role) -> Task:
        attempt_id = clean_surrogates(attempt_id)
        t, a = self._attempt(attempt_id)
        role = self._norm(role)
        if t.current_attempt != attempt_id or a.status != AttemptStatus.ACTIVE:
            raise FleetError(f"{attempt_id} is not the current attempt of {t.id}; re-read the board")
        if t.holder != role:
            raise FleetError(f"{role} does not hold {t.id}")
        return t

    def _dep_done(self, dep) -> bool:
        if dep.startswith("Q-"):
            q = self.questions.get(dep)
            return bool(q and q.resolution)
        d = self.tasks.get(dep)
        return bool(d and d.status == TaskStatus.DONE)

    def _next_generation(self, role):
        prev = self.status_table.get(role)
        return (getattr(prev, "generation", 0) or 0) + 1

    def _set_status(self, role, status, attempt_id=None, lease=None, progress=""):
        if role:
            self.status_table[role] = Heartbeat(
                role, status, attempt_id, self.clock(), lease, progress,
                generation=self._next_generation(role))

    def _unresolved_questions(self, t: Task):
        """Unresolved questions raised on this task (origin attempt),
        in raise order. B5/B5-R1: these block reopening/claiming."""
        return [q for q in self.questions.values()
                if not q.resolution
                and q.attempt_id.partition("#")[0] == t.id]

    def _unresolved_blocker(self, t: Task):
        """The unresolved Q that must keep this card unclaimable:
        the snapshot blocker if it is still unresolved, else the
        earliest unresolved origin Q. None when no Q is pending."""
        existing = t.snapshot.blocker
        if existing and existing in self.questions \
                and not self.questions[existing].resolution:
            return existing
        pending = self._unresolved_questions(t)
        return pending[0].id if pending else None

    def _set_blocker_preserving(self, t: Task, qid):
        """Point snapshot.blocker at qid unless an earlier unresolved
        Q already blocks the card (B5: a newer Q never overwrites an
        unresolved blocker, so resolving the newer one cannot
        unblock the card while the earlier decision is pending)."""
        existing = t.snapshot.blocker
        if existing and existing != qid and existing in self.questions \
                and not self.questions[existing].resolution:
            return
        others = [q for q in self._unresolved_questions(t) if q.id != qid]
        t.snapshot.blocker = others[0].id if others else qid

    def _reopen(self, t: Task):
        # snapshot is deliberately kept so the next claimer continues from it
        # B5-R1: never reopen to a claimable state while an origin Q
        # (especially an irreversible one) is unresolved -- fail /
        # release / lease-expiry / return-for-changes all land here,
        # so the guard lives at this root, not per caller. The card
        # stays BLOCKED with the pending Q as blocker; resolving
        # that Q reopens it (resolve_question).
        t.holder, t.current_attempt, t.lease_expires = None, None, None
        t.assignee = None
        blocker = self._unresolved_blocker(t)
        if blocker:
            t.status = TaskStatus.BLOCKED
            t.snapshot.blocker = blocker
            t.handoff_at, t.ack_stage = None, 0
        else:
            t.status = TaskStatus.OPEN

    def check_transition(self, t: Task, target: TaskStatus):
        target = TaskStatus(target)
        if target not in TASK_TRANSITIONS.get(t.status, set()):
            raise FleetError(
                f"illegal transition {t.id}: {t.status.value} ({TASK_STATUS_LABELS[t.status]})"
                f" -> {target.value} ({TASK_STATUS_LABELS[target]})")
        return target

    def _can_close(self, t: Task, role) -> bool:
        """Only the dispatcher （派单方） or reviewer （验收方） may complete.
        Legacy cards recorded neither: any non-executor may review (the
        pre-nine-state rule), so old boards do not deadlock."""
        role = self._norm(role)
        if role == t.holder:
            return False
        if t.dispatcher is None and t.reviewer is None:
            return True
        return role in {self._norm(t.dispatcher), self._norm(t.reviewer)}

    # ---------- taskflow step 1 helpers (v3 N3/N4) ----------
