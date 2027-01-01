# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
class _BoardValidateMixin:
    @staticmethod
    def category_keyword_hit(title, instruction_text="", extra_texts=()):
        """N4 tripwire: (category, keyword) the text trips, or None.
        Payment checked first: a spend card that also merges is still
        never auto-reassigned either way, payment Q goes to the lead."""
        text = " ".join([str(title or ""), str(instruction_text or "")]
                        + [str(x) for x in extra_texts]).lower()
        for kw in PAYMENT_KEYWORDS:
            if kw in text:
                return "payment", kw
        for kw in R01_KEYWORDS:
            if kw in text:
                return "r01", kw
        return None

    def _block_with_question(self, t, actor, attempt_id, text, resolver):
        """卡住 + Q (N4/N3 chain end): the card stops, a question
        carries the decision to a human; resolving it reopens the card
        (resolve_question B4 path). Returns the Q id."""
        self._q_seq += 1
        qid = f"Q-{self._q_seq:03d}"
        now = self.clock()
        self.questions[qid] = Question(
            qid, attempt_id or f"{t.id}#0", actor, text,
            {"reassign": "改派给指定成员 (人工指定, 不自动)",
             "abandon": "取消这张卡"},
            "reassign", resolver, False, None, None, raised_at=now,
            expires_at=now + QUESTION_EXPIRES_AFTER)
        t.status = TaskStatus.BLOCKED
        t.holder, t.current_attempt, t.lease_expires = None, None, None
        t.assignee = None
        t.handoff_at, t.ack_stage = None, 0
        self._set_blocker_preserving(t, qid)
        self._trim_snapshot(t.snapshot)
        return qid

    def _expire_attempt(self, t, actor, verb):
        """Lease expiry, one branch for sweep and return_expired (N4):
        payment/R-01 cards never return to the pool and are never
        auto-reassigned -- blocked + Q (payment to lead, R-01 to the
        user). Ordinary cards reopen per G-36. Returns Q id or None."""
        _, a = self._attempt(t.current_attempt)
        a.status, a.ended_at = AttemptStatus.EXPIRED, self.clock()
        holder = t.holder
        hb = self.status_table.get(holder) if holder else None
        if not hb or not hb.attempt_id or hb.attempt_id == a.id:
            self._set_status(holder, AgentStatus.LOST, a.id,
                             t.lease_expires, "lease expired")
        if t.category in ("payment", "r01"):
            resolver = LEAD_ROLE if t.category == "payment" else USER_ROLE
            qid = self._block_with_question(
                t, actor, a.id,
                f"{t.category} card {t.id} lease expired (holder {holder}); "
                "never auto-reassigned, human decides next holder",
                resolver)
            self._event(t, actor, verb, a.id,
                        f"{t.category} lease expired -> blocked + {qid} "
                        f"-> {resolver} (not returned to pool)")
            return qid
        self._event(t, actor, verb, a.id, f"holder {holder} lease expired")
        self._reopen(t)
        return None

    # ---------- tasks ----------
    @staticmethod
    def _str_list(value, name):
        """Strict list[str]: a bare string is one bad shape, never an
        iterable of characters; non-str/blank items are refused, not
        coerced (B3: silent mangling)."""
        if value is None:
            return []
        if isinstance(value, (str, bytes, dict)) \
                or not isinstance(value, (list, tuple)):
            raise FleetError(f"{name} must be a list of strings")
        out = []
        for item in value:
            item = clean_surrogates(item)
            if not _visible(item):
                raise FleetError(f"{name} items must be non-blank strings")
            out.append(item)
        return out

    @staticmethod
    def _criteria_list(value, name, key):
        if value is None:
            return []
        if isinstance(value, (str, bytes, dict)) \
                or not isinstance(value, (list, tuple)):
            raise FleetError(f"{name} must be a list of objects")
        out = []
        for c in value:
            if not isinstance(c, dict) \
                    or not isinstance(c.get("text"), str) \
                    or not _visible(clean_surrogates(c["text"])) \
                    or not isinstance(c.get(key), str) \
                    or not _visible(clean_surrogates(c[key])):
                raise FleetError(
                    f"each {name} entry needs text + {key} as non-blank strings")
            out.append({"text": clean_surrogates(c["text"]),
                        key: clean_surrogates(c[key])})
        return out

    @staticmethod
    def _instruction_obj(value):
        if value is None:
            return Instruction()
        if isinstance(value, Instruction):
            instr = value
        elif isinstance(value, dict):
            value = {clean_surrogates(k): v for k, v in value.items()}
            extra = set(value) - {"text", "kind", "source"}
            if extra:
                raise FleetError(f"instruction has unknown fields {sorted(extra)}")
            instr = Instruction(**{k: value[k] for k in
                                   ("text", "kind", "source") if k in value})
        else:
            raise FleetError("instruction must be an object {text, kind, source}")
        for f in ("text", "kind", "source"):
            if not isinstance(getattr(instr, f), str):
                raise FleetError(f"instruction.{f} must be a string")
        return instr

    @staticmethod
    def _validate_six_field(instruction, deliverables, acceptance_criteria, non_goals):
        """Six-field gate at creation: if any field is given, all are
        required and each must be machine-checkable in shape. Returns
        the normalized (instruction, deliverables, criteria, non_goals);
        bad shapes raise FleetError, never TypeError/silent mangling."""
        instruction = Board._instruction_obj(instruction)
        deliverables = Board._str_list(deliverables, "deliverables")
        acceptance_criteria = Board._criteria_list(
            acceptance_criteria, "acceptance_criteria", "check")
        non_goals = Board._criteria_list(non_goals, "non_goals", "judge")
        given = [_visible(instruction.text), bool(deliverables),
                 bool(acceptance_criteria), bool(non_goals)]
        if not any(given):
            return instruction, deliverables, acceptance_criteria, non_goals
        if not all(given):
            raise FleetError("six-field card needs instruction, deliverables, "
                             "acceptance_criteria and non_goals together")
        if instruction.kind not in ("original", "relay"):
            raise FleetError("instruction.kind must be original or relay")
        if not _visible(instruction.source):
            raise FleetError("instruction.source must be non-blank")
        if not _canonical_source(instruction.source):
            raise FleetError(
                "instruction.source must be a canonical lowercase token; "
                "variant spellings are refused, never stored")
        if instruction.kind == "original" and instruction.source not in ("user", "owner"):
            raise FleetError("original instruction must come from the user; "
                             "a member paraphrase is kind=relay with its source")
        if instruction.kind == "relay" and instruction.source in ("user", "owner"):
            raise FleetError("relay instruction must name the member it came from")
        return instruction, deliverables, acceptance_criteria, non_goals

    @staticmethod
    def _six_field_blocker(t):
        """F3 fail-closed: a card carrying any six-field content must
        carry all of it, well-shaped. Stored-shape poisoning that
        decode coerces away (instruction blanked, deliverables /
        criteria dropped to []) leaves a partial card; gates must not
        pass it on the strength of a conclusion bound to evidence that
        no longer exists. A legacy all-empty card returns None."""
        instr = t.instruction
        text = instr.text if isinstance(getattr(instr, "text", None), str) else ""
        kind = instr.kind if isinstance(getattr(instr, "kind", None), str) else ""
        source = instr.source if isinstance(getattr(instr, "source", None), str) else ""
        def str_list_ok(v):
            return isinstance(v, (list, tuple)) and bool(v) and all(
                _visible(x) for x in v)
        def criteria_ok(v, key):
            return isinstance(v, (list, tuple)) and bool(v) and all(
                isinstance(c, dict) and isinstance(c.get("text"), str)
                and _visible(c["text"]) and isinstance(c.get(key), str)
                and _visible(c[key]) for c in v)
        instr_ok = _visible(text) \
            and _canonical_source(source) and (
            (kind == "original" and source in (USER_ROLE, OWNER_ROLE))
            or (kind == "relay" and _visible(source)
                and source not in (USER_ROLE, OWNER_ROLE)))
        parts = [instr_ok, str_list_ok(t.deliverables),
                 criteria_ok(t.acceptance_criteria, "check"),
                 criteria_ok(t.non_goals, "judge")]
        present = [_visible(text), bool(t.deliverables),
                   bool(t.acceptance_criteria), bool(t.non_goals)]
        partial = getattr(t, "six_field_partial", False)
        if not any(present):
            # F3r: total wipe. A card that once carried six-field
            # content (six_field_seen, or amendment markers) but now
            # reads all-empty lost its evidence to decode coercion /
            # destruction; a surviving conclusion must not pass gates.
            # A true legacy card (never seen, v1, no change log) keeps
            # current behavior.
            if getattr(t, "six_field_seen", False) \
                    or getattr(t, "change_log", None) \
                    or getattr(t, "instruction_version", 1) > 1:
                return ("six-field card wiped (all six fields empty but "
                        "the card carried six-field content); restore "
                        "the six fields and re-review")
            if partial:
                return ("six-field card incomplete/partial (blank or "
                        "malformed gate-list entry dropped at decode); "
                        "restore the six fields and re-review")
            return None  # legacy card: no six-field content at all
        if all(parts) and not partial:
            return None
        missing = [name for name, ok in zip(
            ("instruction", "deliverables", "acceptance_criteria",
             "non_goals"), parts) if not ok]
        if partial and not missing:
            missing = ["blank/malformed gate-list entry"]
        return ("six-field card incomplete/partial (missing or malformed: "
                + ", ".join(missing)
                + "); restore the six fields and re-review")
