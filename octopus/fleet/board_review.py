# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardReviewMixin:
    def deliver(self, attempt_id, role, output_ref, head="") -> bool:
        """True: task moved to review. False: stale attempt, kept as reference only.
        B1: a wrong-role delivery on the live, current attempt is rejected,
        not marked stale; only attempts that are no longer current take the
        stale path, and an already-expired attempt keeps its EXPIRED status."""
        attempt_id = clean_surrogates(attempt_id)
        output_ref = clean_surrogates(output_ref)
        head = clean_surrogates(head)
        with self._lock:
            role = self._norm(role)
            t, a = self._attempt(attempt_id)
            if t.current_attempt == attempt_id and a.status == AttemptStatus.ACTIVE:
                if t.holder != role:
                    raise FleetError(f"{role} does not hold {t.id}; only the holder may deliver {attempt_id}")
            else:
                if a.status != AttemptStatus.EXPIRED:
                    a.status = AttemptStatus.STALE_DELIVERY
                t.reference_outputs.append(f"{attempt_id}: {output_ref}")
                self._event(t, role, "deliver", attempt_id, "stale: reference only")
                return False
            if t.unresolved:
                raise FleetError(f"{t.id} has unresolved items {t.unresolved}; "
                                 "cannot deliver until resolved")
            blocker = self._unresolved_blocker(t)
            if blocker:
                # B5-R2: an unresolved origin Q (esp. irreversible)
                # blocks delivery too, not only reopen/claim.
                raise FleetError(f"{t.id} has unresolved question {blocker}; "
                                 "cannot deliver until resolved")
            if t.claimed_instruction_version is not None \
                    and t.claimed_instruction_version != t.instruction_version:
                raise FleetError(f"{t.id} instruction changed to v{t.instruction_version} "
                                 f"since claim (v{t.claimed_instruction_version}); "
                                 "re-read and re-claim before delivering")
            a.status, a.ended_at = AttemptStatus.DELIVERED, self.clock()
            t.conclusion = Conclusion(t.instruction_version, head or output_ref,
                                      "delivered", role)
            t.status, t.lease_expires = TaskStatus.IN_REVIEW, None
            t.reference_outputs.append(f"{attempt_id}: {output_ref}")
            self._event(t, role, "deliver", attempt_id, output_ref)
            self._set_status(role, AgentStatus.DONE, attempt_id, None, "delivered")
            return True

    def review(self, task_id, reviewer, accept: bool, note="", head=None,
               instruction_version=None, actor=None) -> None:
        with self._lock:
            head = clean_surrogates(head)
            t = self._task(task_id)
            if t.status != TaskStatus.IN_REVIEW:
                raise FleetError(f"{task_id} is not in review")
            reviewer = self._norm(reviewer)
            # Executor of record: current attempt + last attempt roles.
            # Holder can diverge (legacy/imported rows: holder None or
            # another agent while executor delivered), so self-accept
            # checks must compare against the attempt roles, not only
            # t.holder (wuse #433 B2).
            executor_roles = {self._norm(a.role) for a in t.attempts
                              if a.id == t.current_attempt} \
                | ({self._norm(t.attempts[-1].role)} if t.attempts else set())
            executor_roles.discard(None)
            if reviewer == t.holder or reviewer in executor_roles:
                raise FleetError("executor may not accept own task （执行者不能自己标完成）")
            if reviewer == LEAD_ROLE:
                # Complete deadlock (cw-wk21tf): dispatcher == holder and
                # reviewer unavailable leaves the configured lead (mapped
                # server-side only, fleet.review) unable to accept a
                # delivered card. Lead non-holder may review with a note;
                # lead == holder is self-acceptance and refused.
                if self._norm(actor) == t.holder \
                        or self._norm(actor) in executor_roles:
                    raise FleetError(
                        "executor may not accept own task; lead holder included")
                if self._norm(actor) in {self._norm(t.dispatcher),
                                         self._norm(t.reviewer)}:
                    pass  # original dispatcher/reviewer path, note optional
                elif not (note or "").strip():
                    raise FleetError("lead review requires a note")
                else:
                    note = (f"actor={self._norm(actor) or LEAD_ROLE} "
                            f"role={LEAD_ROLE} note={note.strip()}")
            elif not self._can_close(t, reviewer):
                raise FleetError(
                    f"only the dispatcher ({t.dispatcher}) or reviewer ({t.reviewer}) "
                    f"may complete {task_id}; {reviewer} may not")
            if accept and t.unresolved:
                raise FleetError(f"{task_id} has unresolved items {t.unresolved}; "
                                 "cannot accept")
            if accept:
                blocker = self._unresolved_blocker(t)
                if blocker:
                    # B5-R2: legacy IN_REVIEW rows raised before the
                    # deliver guard still cannot be accepted while
                    # an origin Q is unresolved. return_for_changes
                    # stays allowed and lands BLOCKED via _reopen.
                    raise FleetError(
                        f"{task_id} has unresolved question {blocker}; "
                        "cannot accept until resolved")
            if accept:
                partial = self._six_field_blocker(t)
                if partial:
                    raise FleetError(f"{task_id} {partial}; cannot accept")
            if accept and t.conclusion is not None:
                c = t.conclusion
                if c.stale or c.instruction_version != t.instruction_version:
                    raise FleetError(f"{task_id} conclusion is stale (bound to instruction "
                                     f"v{c.instruction_version}, card is v{t.instruction_version}); "
                                     "re-review against the current instruction")
                if head is not None and c.head != head:
                    raise FleetError(f"{task_id} conclusion bound to head {c.head}, "
                                     f"not {head}; re-review the new head")
                if instruction_version is not None \
                        and instruction_version != t.instruction_version:
                    raise FleetError(f"{task_id} instruction is v{t.instruction_version}, "
                                     f"reviewer read v{instruction_version}")
            ref = t.current_attempt or t.id
            if accept:
                if t.conclusion is not None:
                    t.conclusion.verdict, t.conclusion.by = "accepted", reviewer
                t.status = TaskStatus.DONE
                self._event(t, reviewer, "accept_done", ref, note)
            else:
                if t.conclusion is not None:
                    t.conclusion.verdict, t.conclusion.by = "returned", reviewer
                self._event(t, reviewer, "return_for_changes", ref, note)
                self._reopen(t)

    # ---------- six-field amendment / merge gate ----------
    def amend_instruction(self, task_id, role, change, impact, instruction=None,
                          deliverables=None, acceptance_criteria=None,
                          non_goals=None, unresolved=None,
                          principal_kind=None) -> Task:
        """Instruction change: appended to change_log with impact scope,
        instruction_version bumps, prior conclusion goes stale.

        Guard (B2/F1): only the dispatcher, the reviewer, or the
        tenant/owner principal may amend; the current holder (executor)
        never may, so it cannot clear its own unresolved items or
        rewrite the criteria it is judged by. Owner authority comes
        from the principal kind, not the role string: an agent
        principal (principal_kind="agent") named "user"/"owner" is
        just an agent. principal_kind=None keeps the direct-Board
        convention that role user/owner is the owner principal (the
        Hub wiring always passes the auth kind). DONE/VOID cards are
        terminal. Only the owner principal may set kind=original — an
        agent amendment naming the owner's words is a relay."""
        with self._lock:
            change = clean_surrogates(change)
            impact = clean_surrogates(impact)
            t = self._task(task_id)
            role = self._norm(role)
            if t.status in (TaskStatus.DONE, TaskStatus.VOID):
                raise FleetError(
                    f"{task_id} is {t.status.value}; terminal cards cannot be amended")
            if role == t.holder and role is not None:
                raise FleetError(
                    f"{role} holds {task_id}; the executor may not amend its own card")
            is_owner = role in (USER_ROLE, OWNER_ROLE) \
                and principal_kind != "agent"
            allowed = {self._norm(t.dispatcher), self._norm(t.reviewer)} - {None}
            # An agent principal may still amend as dispatcher/reviewer
            # under its own id, but a principal-token id never matches
            # a dispatcher/reviewer recorded for the owner principal.
            if principal_kind == "agent" and role in (USER_ROLE, OWNER_ROLE):
                allowed -= {USER_ROLE, OWNER_ROLE}
            if not is_owner and role not in allowed:
                raise FleetError(
                    f"only the dispatcher ({t.dispatcher}), reviewer ({t.reviewer}) "
                    f"or the owner may amend {task_id}; {role} may not")
            if not isinstance(change, str) or not change.strip() \
                    or not isinstance(impact, str) or not impact.strip():
                raise FleetError("amendment needs change + impact （影响范围）")
            new_instr = t.instruction
            if instruction is not None:
                new_instr = self._instruction_obj(instruction)
                if not _visible(new_instr.text):
                    raise FleetError("amended instruction text must be non-blank")
                if new_instr.kind == "original" and not is_owner:
                    raise FleetError(
                        "only the owner may set an original instruction; "
                        "an agent amendment is kind=relay with its source")
            (new_instr, new_deliverables, new_criteria,
             new_non_goals) = self._validate_six_field(
                new_instr,
                t.deliverables if deliverables is None else deliverables,
                t.acceptance_criteria if acceptance_criteria is None else acceptance_criteria,
                t.non_goals if non_goals is None else non_goals)
            new_unresolved = (t.unresolved if unresolved is None
                              else self._str_list(unresolved, "unresolved"))
            if not t.category:
                hit = self.category_keyword_hit(
                    t.title, new_instr.text,
                    [str(x) for x in new_deliverables]
                    + [str(c) for c in new_criteria]
                    + [str(x) for x in new_non_goals]
                    + [str(x) for x in new_unresolved]
                    + [change, impact])
                if hit:
                    raise FleetError(
                        f"category confirmation required: amended text hits "
                        f"{hit[0]} keyword {hit[1]!r}; mark category first")
            if _visible(new_instr.text):
                t.six_field_seen = True
            t.instruction = new_instr
            t.deliverables = new_deliverables
            t.acceptance_criteria = new_criteria
            t.non_goals = new_non_goals
            t.unresolved = new_unresolved
            t.instruction_version += 1
            if t.conclusion is not None:
                t.conclusion.stale = True
            t.change_log.append({
                "at": self.clock().isoformat(timespec="minutes"),
                "by": self._norm(role), "change": change, "impact": impact,
                "instruction_version": t.instruction_version})
            self._event(t, role, "escalate", t.id,
                        f"instruction amended to v{t.instruction_version}: {change}")
            return t

    def merge_gate(self, task_id, head, instruction_version=None) -> dict:
        """Machine gate before merge: the card must be DONE with an
        accepted conclusion binding the exact head + current
        instruction version, no unresolved items. Delivered-but-not-
        accepted and returned-for-changes are never ok (B1)."""
        head = clean_surrogates(head)
        with self._lock:
            t = self._task(task_id)
            blockers = []
            if t.status != TaskStatus.DONE:
                blockers.append(
                    f"status is {t.status.value}, not done (not accepted)")
            if t.unresolved:
                blockers.append(f"unresolved: {t.unresolved}")
            blocker = self._unresolved_blocker(t)
            if blocker:
                # B5-R2: merge gate never ok while an origin Q is
                # unresolved, even on a legacy DONE/accepted row.
                blockers.append(f"unresolved question: {blocker}")
            partial = self._six_field_blocker(t)
            if partial:
                blockers.append(partial)
            c = t.conclusion
            if c is None:
                blockers.append("no conclusion bound yet (deliver first)")
            else:
                if c.verdict != "accepted":
                    blockers.append(
                        f"conclusion verdict is {c.verdict or 'none'}, not accepted")
                if c.stale:
                    blockers.append("conclusion stale after instruction amendment")
                if c.instruction_version != t.instruction_version:
                    blockers.append(f"conclusion bound to instruction "
                                    f"v{c.instruction_version}, card v{t.instruction_version}")
                if c.head != head:
                    blockers.append(f"conclusion bound to head {c.head}, merge head {head}")
            if instruction_version is not None \
                    and instruction_version != t.instruction_version:
                blockers.append(f"merge instruction v{instruction_version}, "
                                f"card v{t.instruction_version}")
            return {"task_id": t.id, "ok": not blockers, "blockers": blockers,
                    "instruction_version": t.instruction_version,
                    "conclusion_head": c.head if c else None}

    # ---------- handoff / suspend / void / generic transition ----------
