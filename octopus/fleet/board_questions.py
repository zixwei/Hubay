# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardQuestionsMixin:
    def record_failure(self, attempt_id, role, method, why) -> dict:
        with self._lock:
            why = clean_surrogates(why)
            t = self._require_current(attempt_id, role)
            m = clean_surrogates(method).strip().lower()
            # Circuit breaker is enforced here, not advisory: a banned
            # method may not be tried again, so it stops counting.
            self.check_method(t.id, m)
            t.method_failures[m] = t.method_failures.get(m, 0) + 1
            n = t.method_failures[m]
            t.snapshot.failed.append(f"[{m}] {why} (#{n})")
            self._trim_snapshot(t.snapshot)
            tripped = n >= BREAKER_SAME_METHOD and m not in t.banned_methods
            if tripped:
                t.banned_methods.append(m)
                t.snapshot.failed[-1] += " - breaker tripped"
                self._trim_snapshot(t.snapshot)
                self._event(t, role, "breaker_switch", attempt_id, f"[{m}] banned")
            t.version += 1
            return {"method_failures": n, "breaker_tripped": tripped, "banned": list(t.banned_methods)}

    def check_method(self, task_id, method) -> None:
        method = clean_surrogates(method)
        if method.strip().lower() in self._task(task_id).banned_methods:
            raise FleetError(f"method [{method}] is banned on {task_id} by circuit breaker; switch route")

    def fail_attempt(self, attempt_id, role, why) -> dict:
        """Whole attempt failed. 3 failed attempts on one task -> blocked + escalate to lead.
        B4: the escalated task gets a Q for the lead and a way back: when
        that Q is resolved the task reopens to OPEN and is claimable again,
        instead of staying BLOCKED forever."""
        with self._lock:
            t = self._require_current(attempt_id, role)
            _, a = self._attempt(attempt_id)
            a.status, a.ended_at, a.note = AttemptStatus.FAILED, self.clock(), why
            failed = sum(1 for x in t.attempts if x.status == AttemptStatus.FAILED)
            self._reopen(t)
            escalated = failed >= BREAKER_TASK_ATTEMPTS
            escalation_question = None
            if escalated:
                t.status = TaskStatus.BLOCKED
                self._q_seq += 1
                escalation_question = f"Q-{self._q_seq:03d}"
                now = self.clock()
                q = Question(escalation_question, attempt_id, role,
                             f"Task {t.id} failed {failed} attempts; what next?",
                             {"retry": "retry with a new route", "abandon": "abandon the task"},
                             "retry", LEAD_ROLE, True, None, None, raised_at=now,
                             expires_at=now + QUESTION_EXPIRES_AFTER)
                self.questions[escalation_question] = q
                self._set_blocker_preserving(t, escalation_question)
                self._trim_snapshot(t.snapshot)
                self._event(t, role, "escalate", attempt_id, f"{failed} failed attempts -> {LEAD_ROLE} ({escalation_question})")
            else:
                self._event(t, role, "release", attempt_id, f"failed: {why}")
            self._set_status(role, AgentStatus.IDLE)
            return {"failed_attempts": failed, "escalated_to": LEAD_ROLE if escalated else None,
                    "escalation_question": escalation_question}

    def raise_question(self, attempt_id, role, text, options: dict, recommendation, resolver,
                       reversible: bool, default_option=None, blocked_part=None,
                       hand_off_part=False, release_parent=False) -> dict:
        """Never wait idle: register Q, split the blocked part (suspended or handed off),
        optionally release the parent, and return what to claim next."""
        with self._lock:
            t = self._require_current(attempt_id, role)
            if not options or len(options) < 2:
                raise FleetError("a question needs at least 2 options")
            if not resolver:
                raise FleetError("a question needs a named resolver role")
            if default_option and not reversible:
                raise FleetError("irreversible questions may not have a default")
            if default_option and default_option not in options:
                raise FleetError("default must be one of the options")
            self._q_seq += 1
            qid = f"Q-{self._q_seq:03d}"
            now = self.clock()
            q = Question(qid, attempt_id, role, text, dict(options), recommendation, resolver,
                         reversible, default_option,
                         now + QUESTION_DEFAULT_AFTER if default_option else None,
                         raised_at=now, expires_at=now + QUESTION_EXPIRES_AFTER)
            self.questions[qid] = q
            self._set_blocker_preserving(t, qid)
            self._event(t, role, "block", attempt_id, f"{qid} -> {resolver}")
            sub_id = None
            if blocked_part:
                n = len([x for x in self.tasks if x.startswith(t.id + ".")]) + 1
                sub_id = f"{t.id}.{n}"
                self.add_task(sub_id, blocked_part, depends_on=[qid], parent=t.id,
                              status=TaskStatus.OPEN if hand_off_part else TaskStatus.SUSPENDED,
                              category=t.category,
                              confirm_category=not t.category)
                self._event(t, role, "split", attempt_id,
                            f"{sub_id} {'handed off' if hand_off_part else 'suspended'} on {qid}")
            if release_parent:
                self.release(attempt_id, role, f"whole task blocked on {qid}")
            else:
                # B4: the blocked task and its holder are BLOCKED, not working.
                # The holder keeps the lease and works the unblocked part;
                # it must not also claim a new task (G-06, one task at a time).
                t.status = TaskStatus.BLOCKED
                self._set_status(role, AgentStatus.BLOCKED, attempt_id, t.lease_expires,
                                 f"{qid} raised; continuing unblocked part")
            nxt = [x.id for x in self.claimable() if x.id != t.id] if release_parent else []
            q.switched_to = nxt[0] if (nxt and release_parent) else None
            return {"question": qid, "subtask": sub_id, "next_claimable": nxt}

    def resolve_question(self, qid, option, resolver_role, _default=False):
        with self._lock:
            qid = clean_surrogates(qid)
            option = clean_surrogates(option)
            resolver_role = clean_surrogates(resolver_role)
            q = self.questions.get(qid)
            if q is None:
                raise FleetError(f"unknown question {qid}")
            if q.resolution:
                raise FleetError(f"{qid} already resolved ({q.resolution}); first answer wins")
            if not _default and resolver_role != q.resolver:
                raise FleetError(f"{qid} must be resolved by {q.resolver}")
            if option not in q.options:
                raise FleetError("unknown option")
            q.resolution, q.resolved_by = option, ("default" if _default else resolver_role)
            if _default:
                # N1: default execution is marked and the resolver is
                # notified (event -> ledger + wake routing); a user
                # resolver gets this single result push (G-09), no
                # repeated urging before it.
                q.default_executed = True
            reopened = []
            for t in self.tasks.values():
                if qid in t.depends_on and t.status == TaskStatus.SUSPENDED:
                    t.status = TaskStatus.OPEN
                    reopened.append(t.id)
                    self._event(t, q.resolved_by, "unblock", qid, f"option {option}")
                if t.snapshot.blocker == qid or (
                        q.attempt_id.partition("#")[0] == t.id):
                    t.snapshot.decisions.append(
                        f"{qid} -> {option} (by {q.resolved_by})")
                    others = [x for x in self.questions.values()
                              if x.id != qid and not x.resolution
                              and x.attempt_id.partition("#")[0] == t.id]
                    if option == "abandon" and set(q.options) == {
                            "reassign", "abandon"}:
                        t.status = TaskStatus.VOID
                        t.holder, t.current_attempt = None, None
                        t.lease_expires, t.assignee = None, None
                        t.snapshot.blocker = "none"
                    elif t.snapshot.blocker == qid and not others:
                        if t.status == TaskStatus.BLOCKED:
                            t.status, t.holder, t.current_attempt, t.lease_expires = TaskStatus.OPEN, None, None, None
                            reopened.append(t.id)
                        t.snapshot.blocker = "none"
                    elif others and t.snapshot.blocker == qid:
                        t.snapshot.blocker = others[0].id
                    self._trim_snapshot(t.snapshot)
            # B6: always wake the asker, even when no subtask was split off.
            # The event ref is the Q id, so event_wake_targets routes it to
            # the role that raised the Q.
            task_id, _, _ = q.attempt_id.partition("#")
            origin = self.tasks.get(task_id)
            if origin is not None:
                self._event(origin, q.resolved_by, "unblock", qid, f"option {option}")
                if _default:
                    self._event(origin, q.resolved_by, "question_default", qid,
                                f"按默认执行 {qid} -> {option}; notify resolver {q.resolver}")
            return reopened

    # action cards: hard guard for irreversible / spend / overreach
    def propose_action(self, attempt_id, role, action, kind, impact, if_not_done,
                       rollback, confirmer) -> str:
        with self._lock:
            # B2: only the user may confirm an action card, never the
            # proposer, never another agent. USER_ROLE is defined in
            # constants and is the only acceptable confirmer.
            from .constants import USER_ROLE
            if self._norm(confirmer) != USER_ROLE:
                raise FleetError(f"action card confirmer must be {USER_ROLE!r}, not {confirmer!r}")
            if self._norm(role) == USER_ROLE:
                raise FleetError("the user may not propose an action card for themselves")
            t = self._require_current(attempt_id, role)
            self._a_seq += 1
            cid = f"A-{self._a_seq:03d}"
            self.cards[cid] = ActionCard(cid, attempt_id, role, action, ActionKind(kind), impact,
                                         if_not_done, rollback, confirmer)
            self._event(t, role, "action_card", attempt_id, f"{cid} {ActionKind(kind).value} -> {confirmer}")
            return cid

    def decide_action(self, card_id, who, confirm: bool, reason="") -> None:
        with self._lock:
            from .constants import USER_ROLE
            card_id = clean_surrogates(card_id)
            who = clean_surrogates(who)
            reason = clean_surrogates(reason)
            c = self.cards.get(card_id)
            if c is None:
                raise FleetError(f"unknown action card {card_id}")
            if self._norm(who) != USER_ROLE or self._norm(c.confirmer) != USER_ROLE:
                raise FleetError(f"{card_id} must be decided by {USER_ROLE!r} only")
            if self._norm(who) == self._norm(c.proposed_by):
                raise FleetError(f"{card_id} may not be decided by its proposer")
            if who != c.confirmer:
                raise FleetError(f"{card_id} must be decided by {c.confirmer}")
            if c.status != CardStatus.PENDING:
                raise FleetError(f"{card_id} already {c.status.value}")
            c.status = CardStatus.CONFIRMED if confirm else CardStatus.REJECTED
            c.decided_by, c.decided_at, c.reason = who, self.clock(), reason
            if not confirm and reason:
                t, _ = self._attempt(c.attempt_id)
                t.snapshot.decisions.append(f"{card_id} rejected: {reason} -> switch route")
                self._trim_snapshot(t.snapshot)
            # B6: deciding an action card wakes its proposer, even though
            # no subtask exists. The event ref is the card id, so
            # event_wake_targets routes it to the proposer.
            t, _ = self._attempt(c.attempt_id)
            self._event(t, who, "action_card", card_id,
                        f"{card_id} {'confirmed' if confirm else 'rejected'}")

    def guard_action(self, card_id, action) -> ActionCard:
        """Call right before executing any irreversible/spend/overreach tool.
        Raises unless the exact action's card is confirmed; one use only."""
        with self._lock:
            card_id = clean_surrogates(card_id)
            action = clean_surrogates(action)
            c = self.cards.get(card_id)
            if not c or c.action != action:
                raise FleetError("no action card for this exact action")
            if c.status != CardStatus.CONFIRMED:
                raise FleetError(f"{card_id} is {c.status.value}; not confirmed")
            c.status = CardStatus.EXECUTED
            return c
