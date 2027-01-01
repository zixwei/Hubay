# board.py split part (move-only, 2027-01-01): exec'd into
# octopus.fleet.board facade globals; not importable alone.
# ---------- rendering ----------
def _ts(d):
    return d.isoformat(timespec="minutes") if d else "-"


def render_snapshot(s: Snapshot) -> str:
    # B3: empty sections carry no placeholder lines, so the 20-line cap
    # leaves room for real content instead of ~12 lines of "- -".
    L = [f"## Handoff snapshot (updated {_ts(s.updated_at)} by {s.updated_by or '-'} @ {s.attempt_id or '-'})",
         f"**Goal**: {s.goal or '-'}", "**Acceptance**:"]
    L += [f"- [ ] {x}" for x in s.acceptance]
    L += ["**Done**:"] + [f"- {x}" for x in s.done]
    L += ["**Tried and failed**:"] + [f"- {x}" for x in s.failed]
    L += ["**Decisions**:"] + [f"- {x}" for x in s.decisions]
    L += [f"**Blocker**: {s.blocker}", "**Next**:"]
    L += [f"{i}. {x}" for i, x in enumerate(s.next_steps, 1)]
    if s.cautions:
        L += ["**Cautions**:"] + [f"- {x}" for x in s.cautions]
    return "\n".join(L)


def render_task_card(t: Task) -> str:
    head = [f"Task: {t.id}  Title: {t.title}",
            f"Status: {t.status.value} ({TASK_STATUS_LABELS[t.status]})",
            f"Depends on: {', '.join(t.depends_on) or '-'}", f"Holder: {t.holder or '-'}",
            f"Current attempt: {t.current_attempt or '-'}", f"Lease expires: {_ts(t.lease_expires)}",
            f"Dispatcher: {t.dispatcher or '-'}  Reviewer: {t.reviewer or '-'}  "
            f"Assignee （待接手）: {t.assignee or '-'}",
            "Attempts:"]
    head += [f"  {a.id} {a.role} {_ts(a.started_at)} {a.status.value}" + (f" ({a.note})" if a.note else "")
             for a in t.attempts] or ["  -"]
    if t.banned_methods:
        head.append(f"Banned methods: {', '.join(t.banned_methods)}")
    if t.instruction.text:
        head += [f"Instruction (v{t.instruction_version}, {t.instruction.kind} "
                 f"from {t.instruction.source}): {t.instruction.text}",
                 f"Priority: {t.priority}  Blocking-release （堵版）: {t.blocking_release}",
                 "Deliverables: " + "; ".join(t.deliverables),
                 "Acceptance (check): " + "; ".join(
                     f"{c.get('text')} [{c.get('check')}]" for c in t.acceptance_criteria),
                 "Non-goals (judge): " + "; ".join(
                     f"{n.get('text')} [{n.get('judge')}]" for n in t.non_goals)]
        if t.unresolved:
            head.append("Unresolved: " + "; ".join(t.unresolved))
        if t.conclusion:
            head.append(f"Conclusion: {t.conclusion.verdict} bound to instruction "
                        f"v{t.conclusion.instruction_version} head {t.conclusion.head}"
                        + (" STALE" if t.conclusion.stale else ""))
        head += [f"Change v{c['instruction_version']} by {c['by']}: {c['change']} "
                 f"(impact: {c['impact']})" for c in t.change_log]
    return "\n".join(head + ["", render_snapshot(t.snapshot), "", "## Events (append-only)"]
                     + [e.line() for e in t.events])
