# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardTasksMixin:
    def add_task(self, task_id, title, depends_on=(), parent=None, status=TaskStatus.OPEN,
                 dispatcher=None, reviewer=None, assignee=None, acceptance=(),
                 instruction=None, deliverables=(), acceptance_criteria=(),
                 non_goals=(), priority=0, blocking_release=False,
                 unresolved=(), category="", confirm_category=False) -> Task:
        with self._lock:
            task_id = clean_surrogates(task_id)
            title = clean_surrogates(title)
            if task_id in self.tasks:
                raise FleetError(f"{task_id} exists")
            status = TaskStatus(status)
            assignee = self._norm(assignee) if assignee else None
            reviewer = self._norm(reviewer) if reviewer else None
            if assignee and reviewer and assignee == reviewer:
                raise FleetError(
                    "reviewer may not be the assignee "
                    "(执行者不能自验收: reviewer must differ from assignee)")
            if assignee and status == TaskStatus.OPEN:
                status = TaskStatus.PENDING_HANDOFF
            if status == TaskStatus.PENDING_HANDOFF and not assignee:
                raise FleetError("pending_handoff （待接手） needs a designated assignee")
            if not isinstance(task_id, str) or not task_id.strip() \
                    or not isinstance(title, str) or not title.strip():
                raise FleetError("task_id and title must be non-blank strings")
            if isinstance(priority, bool) or not isinstance(priority, int) \
                    or not -100 <= priority <= 100:
                raise FleetError("priority must be an int in [-100, 100]")
            if not isinstance(blocking_release, bool):
                raise FleetError("blocking_release must be a bool")
            explicit_instruction = instruction is not None
            (instruction, deliverables, acceptance_criteria,
             non_goals) = self._validate_six_field(
                instruction, deliverables, acceptance_criteria, non_goals)
            category = (category or "").strip().lower() if isinstance(category, str) else category
            if category not in TASK_CATEGORIES:
                raise FleetError(f"category must be one of {TASK_CATEGORIES}, not {category!r}")
            if not category and not confirm_category:
                hit = self.category_keyword_hit(
                    title, instruction.text,
                    [str(x) for x in deliverables]
                    + [str(c) for c in acceptance_criteria]
                    + [str(x) for x in non_goals]
                    + [str(x) for x in unresolved])
                if hit:
                    raise FleetError(
                        f"category confirmation required: card text hits "
                        f"{hit[0]} keyword {hit[1]!r}; mark category={hit[0]!r} "
                        "or pass confirm_category=True to confirm ordinary")
            if explicit_instruction and not _visible(instruction.text):
                # Whitespace-only instruction is a bad shape, not a
                # legacy card (B3).
                raise FleetError("instruction.text must be non-blank")
            t = Task(task_id, title, self._str_list(depends_on, "depends_on"),
                     status=status, parent=parent,
                     dispatcher=self._norm(dispatcher) if dispatcher else None,
                     reviewer=reviewer,
                     assignee=assignee, instruction=instruction,
                     deliverables=deliverables,
                     acceptance_criteria=acceptance_criteria,
                     non_goals=non_goals,
                     priority=priority, blocking_release=blocking_release,
                     unresolved=self._str_list(unresolved, "unresolved"),
                     six_field_seen=_visible(instruction.text),
                     category=category,
                     handoff_at=self.clock() if status == TaskStatus.PENDING_HANDOFF else None,
                     handoff_from=self._norm(dispatcher) if status == TaskStatus.PENDING_HANDOFF and dispatcher else None)
            if acceptance:
                t.snapshot.acceptance = self._str_list(acceptance, "acceptance")
            self.tasks[task_id] = t
            return t

    def set_category(self, task_id, role, category) -> Task:
        """N4: creator marks at creation; the lead （总协调） or the
        dispatcher/user may re-mark. Every change lands as an event
        (ledger). The mark decides expiry/reassign behaviour only; it
        is not R-01 consent."""
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            category = (category or "").strip().lower() if isinstance(category, str) else category
            if category not in TASK_CATEGORIES:
                raise FleetError(f"category must be one of {TASK_CATEGORIES}, not {category!r}")
            if role not in {self._norm(t.dispatcher), LEAD_ROLE, USER_ROLE, OWNER_ROLE}:
                raise FleetError(
                    f"only the dispatcher ({t.dispatcher}), lead or user "
                    f"may re-mark {task_id}; {role} may not")
            if t.category and not category:
                active = bool(t.current_attempt) or \
                    t.status == TaskStatus.PENDING_HANDOFF or \
                    (t.snapshot.blocker in self.questions
                     and not self.questions[t.snapshot.blocker].resolution)
                if active and role not in (LEAD_ROLE, USER_ROLE, OWNER_ROLE):
                    raise FleetError(
                        "cannot downgrade category while attempt/handoff/"
                        "system question is active; lead/user only")
                if active:
                    raise FleetError(
                        "cannot downgrade category while attempt/handoff/"
                        "system question is active")
            old = t.category
            t.category = category
            self._event(t, role, "category", t.id, f"{old or 'ordinary'} -> {category or 'ordinary'}")
            return t

    def set_reviewer(self, task_id, role, reviewer) -> Task:
        """落 reviewer (qa-s18): a card delivered with reviewer=None
        deadlocked -- accept 409s for everyone but dispatcher/lead and
        no endpoint could name the acceptor. Tenant/user, dispatcher
        or lead may name (or replace) the reviewer of an in_review
        card; the reviewer may never be the holder/executor/assignee
        (执行者不能自验收). Same reviewer again is idempotent."""
        with self._lock:
            role = self._norm(role)
            t = self._task(task_id)
            reviewer = self._norm(reviewer)
            if not reviewer or not isinstance(reviewer, str):
                raise FleetError("reviewer is required")
            if role not in {self._norm(t.dispatcher), LEAD_ROLE,
                            USER_ROLE, OWNER_ROLE}:
                raise FleetError(
                    f"only the dispatcher ({t.dispatcher}), lead or user "
                    f"may set the reviewer of {task_id}; {role} may not")
            if t.status != TaskStatus.IN_REVIEW:
                raise FleetError(
                    f"{task_id} is {t.status.value}, not in_review; "
                    "reviewer can only be set while in review")
            executor_roles = {self._norm(a.role) for a in t.attempts
                              if a.id == t.current_attempt} \
                | ({self._norm(t.attempts[-1].role)} if t.attempts else set())
            executor_roles.discard(None)
            if reviewer in executor_roles or reviewer == t.holder \
                    or reviewer == self._norm(t.assignee):
                raise FleetError(
                    "reviewer may not be the executor/holder/assignee "
                    "(执行者不能自验收: reviewer must differ from executor)")
            if self._norm(t.reviewer) == reviewer:
                return t
            old = t.reviewer
            t.reviewer = reviewer
            self._event(t, role, "reviewer", t.id,
                        f"{old or '-'} -> {reviewer}")
            return t

    def stocktake_categories(self, actor="sweeper") -> dict:
        """N4 存量处置: one-shot scan of cards the old sweep already
        returned to the pool (open, last attempt expired). Freeze
        claim on the whole batch first, then identify payment/R-01 by
        mark or keyword and move those to blocked + Q; the rest
        unfreeze. The disposition list lands as events (ledger)."""
        with self._lock:
            batch = [t for t in self.tasks.values()
                     if t.status == TaskStatus.OPEN and t.attempts
                     and t.attempts[-1].status == AttemptStatus.EXPIRED]
            for t in batch:
                t.claim_frozen = True
            moved, kept = [], []
            for t in batch:
                cat = t.category
                if not cat:
                    hit = self.category_keyword_hit(t.title, t.instruction.text)
                    cat = hit[0] if hit else ""
                if cat in ("payment", "r01"):
                    t.category = cat
                    resolver = LEAD_ROLE if cat == "payment" else USER_ROLE
                    qid = self._block_with_question(
                        t, actor, t.attempts[-1].id,
                        f"stocktake: {cat} card {t.id} was returned to the "
                        "pool by the old sweep; human decides next holder",
                        resolver)
                    t.claim_frozen = False
                    self._event(t, actor, "stocktake", t.id,
                                f"{cat} -> blocked + {qid} -> {resolver}")
                    moved.append({"task_id": t.id, "category": cat, "question": qid})
                else:
                    t.claim_frozen = False
                    kept.append(t.id)
            return {"moved": moved, "kept_open": kept}
