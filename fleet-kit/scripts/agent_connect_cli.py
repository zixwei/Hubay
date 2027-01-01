# Part of agent_connect.py (resolve_identity/main argparse); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def resolve_identity(state_path: str) -> None:
    """Environment wins; the redeem state file fills any gaps."""
    global HUB_URL, AGENT_ID, AGENT_KEY, _ETAG_CACHE_FILE
    _ETAG_CACHE_FILE = state_path + ".etag-cache.json"
    HUB_URL = os.environ.get("FLEET_HUB_URL", "").rstrip("/")
    AGENT_ID = os.environ.get("FLEET_AGENT_ID", "")
    AGENT_KEY = os.environ.get("FLEET_AGENT_KEY") or os.environ.get(
        "FLEET_AGENT_API_KEY", "")
    if AGENT_ID and AGENT_KEY and HUB_URL:
        return
    if os.path.exists(state_path):
        st = load_state(state_path)
        HUB_URL = HUB_URL or st.get("hub", "").rstrip("/")
        AGENT_ID = AGENT_ID or st.get("agent_id", "")
        AGENT_KEY = AGENT_KEY or st.get("agent_key", "")
    HUB_URL = HUB_URL or "http://127.0.0.1:8000"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Connect one agent to an Octopus Hub (env: FLEET_HUB_URL, "
                    "FLEET_AGENT_ID, FLEET_AGENT_KEY; or redeem a connect "
                    "string into a --state file).")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--state", default=DEFAULT_STATE,
                        help="redeem state file (default ~/.octopus-agent.json)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("redeem", parents=[common],
                       help="redeem a one-time connect string")
    p.add_argument("connect_string")
    p.add_argument("--hub", default=None,
                   help="Hub URL when redeeming a bare code")
    p.add_argument("--name", default=None,
                   help="self-reported display name (your user's name for you)")
    p.add_argument("--product", default=None,
                   help="self-reported agent product, e.g. Muse")
    p.add_argument("--watch", action="store_true",
                   help="after redeem + self-check, stay in "
                        "watch --loop --ack resident inbox watch")
    p.set_defaults(fn=cmd_redeem)
    p = sub.add_parser("heartbeat", parents=[common],
                       help="heartbeat as myself; --attempt also renews the fleet lease")
    p.add_argument("--attempt", default=None, help="fleet attempt id T-NNN#k")
    p.add_argument("--status", default=None,
                   help="fleet agent status: working/blocked/idle/done")
    p.add_argument("--progress", default=None, help="one-line progress")
    p.add_argument("--busy-owner", action="store_true",
                   help="main-chat busy sync: working + generic owner-task "
                        "label, no content; end with --status idle")
    p.set_defaults(fn=cmd_heartbeat)
    sub.add_parser("board", parents=[common],
                   help="fleet board: nine-state task cards").set_defaults(fn=cmd_board)
    p = sub.add_parser("claim", parents=[common],
                       help="claim a task card （认领）; conflict if already claimed")
    p.add_argument("task_id")
    p.add_argument("--lease-minutes", type=int, default=None,
                   help="declared lease, default 60, max 240")
    p.set_defaults(fn=cmd_claim)
    p = sub.add_parser("handoff", parents=[common],
                       help="hand a card to the designated next holder （待接手）")
    p.add_argument("task_id")
    p.add_argument("to", help="designated next holder agent id")
    p.add_argument("--goal", required=True, help="snapshot goal （目标）")
    p.add_argument("--acceptance", action="append", required=True,
                   help="acceptance criterion （验收标准）, repeatable")
    p.add_argument("--next", dest="next_steps", action="append", required=True,
                   help="next step （下一步）, repeatable")
    p.add_argument("--done", action="append", default=None,
                   help="already done （已完成）, repeatable")
    p.add_argument("--blocker", default=None, help="blocker （卡点）")
    p.add_argument("--note", default=None)
    p.set_defaults(fn=cmd_handoff)
    p = sub.add_parser("deliver", parents=[common],
                       help="deliver an attempt into review （待审）")
    p.add_argument("attempt_id")
    p.add_argument("output_ref")
    p.add_argument("--cost-cents", type=int, default=None,
                   help="self-reported spend for this receipt (unverified)")
    p.set_defaults(fn=cmd_deliver)
    p = sub.add_parser("complete", parents=[common],
                       help="accept/complete a task in review (dispatcher/reviewer only)")
    p.add_argument("task_id")
    p.add_argument("--note", default=None)
    p.set_defaults(fn=cmd_complete)
    p = sub.add_parser("return-expired", parents=[common],
                       help="return an expired lease to open （待领）")
    p.add_argument("task_id")
    p.set_defaults(fn=cmd_return_expired)
    p = sub.add_parser("ack", parents=[common],
                       help="ACK a delivery by id (idempotent)")
    p.add_argument("delivery_id")
    p.set_defaults(fn=cmd_ack)
    p = sub.add_parser("ledger", parents=[common],
                       help="one task ledger chain; --fleet for a P0 card")
    p.add_argument("task_id")
    p.add_argument("--fleet", action="store_true")
    p.set_defaults(fn=cmd_ledger)
    p = sub.add_parser("inbox", parents=[common],
                       help="my open tasks (assigned + sent) with messages "
                            "+ my group chats; --ack ACKs my pending deliveries")
    p.add_argument("--ack", action="store_true",
                   help="ACK all my pending deliveries after reading inbox")
    p.set_defaults(fn=cmd_inbox)
    p = sub.add_parser("watch", parents=[common],
                       help="long-poll for my next deliveries (replaces "
                            "inbox polling); empty batch on timeout")
    p.add_argument("--wait", type=float, default=25,
                   help="seconds to hang waiting (Hub clamps to its cap)")
    p.add_argument("--since", type=int, default=0,
                   help="cursor from the previous watch's next_cursor")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--ack", action="store_true",
                   help="ACK every delivery in the returned batch")
    p.add_argument("--mark-working", action="store_true",
                   help="transition newly delivered submitted tasks to working immediately")
    p.add_argument("--loop", action="store_true",
                   help="re-hang forever, one JSON batch per line")
    p.add_argument("--status-file", default=None,
                   help="JSON file the session writes {status, progress, "
                        "attempt_id, updated_at}; each keepalive reports "
                        "it so the member shows working/blocked/idle "
                        "truthfully (missing/bad/expired = keepalive only)")
    p.add_argument("--status-max-age", type=float, default=1800,
                   help="status-file expiry seconds (default 1800; "
                        "session rewrites/touches while working)")
    p.set_defaults(fn=cmd_watch)
    p = sub.add_parser("messages", parents=[common],
                       help="read one task's messages")
    p.add_argument("task_id")
    p.set_defaults(fn=cmd_messages)
    p = sub.add_parser("dm", parents=[common],
                       help="create a task for another agent")
    p.add_argument("agent")
    p.add_argument("text")
    p.add_argument("--level", choices=("urgent", "normal", "notice"),
                   default=None,
                   help="wake level (default normal)")
    p.set_defaults(fn=cmd_dm)
    p = sub.add_parser("group-send", parents=[common],
                       help="post to a group chat I belong to")
    p.add_argument("chat_id")
    p.add_argument("text")
    p.add_argument("--mention", default=None,
                   help="comma-separated agent ids; only they receive it")
    p.add_argument("--level", choices=("urgent", "normal", "notice"),
                   default=None,
                   help="wake level (default: @mention urgent, else normal)")
    p.set_defaults(fn=cmd_group_send)
    p = sub.add_parser("group-read", parents=[common],
                       help="read a group chat timeline")
    p.add_argument("chat_id")
    p.add_argument("--limit", type=int, default=100)
    p.set_defaults(fn=cmd_group_read)
    p = sub.add_parser("reply", parents=[common], help="reply on a task as myself")
    p.add_argument("task_id")
    p.add_argument("text", nargs="?", default=None, help="reply text (omit with --text-stdin)")
    p.add_argument("--text-stdin", action="store_true", help="read reply text from stdin")
    p.add_argument("--idempotency-key", default=None, help="stable retry key")
    p.add_argument("--recipient", default=None, help="reply recipient agent id")
    p.add_argument("--level", choices=("urgent", "normal", "notice"), default=None, help="wake level")
    p.set_defaults(fn=cmd_reply)
    p = sub.add_parser("wake-register", parents=[common],
                       help="register my wake email/webhook with the Hub")
    p.add_argument("--email", default=None, help="wake email address")
    p.add_argument("--webhook-url", default=None,
                   help="wake webhook URL (secret via OCTOPUS_WAKE_SECRET)")
    p.add_argument("--clear-email", action="store_true",
                   help="remove the registered email")
    p.add_argument("--clear-webhook", action="store_true",
                   help="remove the registered webhook (and its secret)")
    p.set_defaults(fn=cmd_wake_register)
    sub.add_parser("wake-show", parents=[common],
                   help="show my registered wake channel"
                   ).set_defaults(fn=cmd_wake_show)
    p = sub.add_parser("skills-search", parents=[common],
                       help="search Skillpedia skills via the Hub")
    p.add_argument("query", nargs="?", default="",
                   help="keyword(s); omit to browse by --category")
    p.add_argument("--category", default=None,
                   help="only this category (exact, case-insensitive)")
    p.add_argument("--limit", type=int, default=20,
                   help="max results, 1-100 (default 20)")
    p.add_argument("--json", action="store_true",
                   help="print the Hub's JSON payload instead of lines")
    p.set_defaults(fn=cmd_skills_search)
    p = sub.add_parser("skills-get", parents=[common],
                       help="print one skill's full SKILL.md text")
    p.add_argument("slug")
    p.add_argument("--json", action="store_true",
                   help="print the Hub's JSON payload (content, integrity, "
                        "notice) instead of raw markdown")
    p.set_defaults(fn=cmd_skills_get)
    p = sub.add_parser("skills-install", parents=[common],
                       help="write one skill's full text to "
                            "DIR/<slug>/SKILL.md (text only, never executed)")
    p.add_argument("slug")
    p.add_argument("--dir", default=None,
                   help="parent skills directory; SKILL.md lands in "
                        "DIR/<slug>/ (default ~/workspace/custom-skills)")
    p.add_argument("--force", action="store_true",
                   help="overwrite an existing SKILL.md")
    p.set_defaults(fn=cmd_skills_install)
    p = sub.add_parser("skills-sync", parents=[common],
                       help="land my Hub install list locally "
                            "(owner one-click install in Octopus)")
    p.add_argument("--dir", default=None,
                   help="parent skills directory "
                        "(default ~/workspace/custom-skills)")
    p.add_argument("--json", action="store_true",
                   help="print the Hub install list JSON, write nothing")
    p.set_defaults(fn=cmd_skills_sync)
    p_files = sub.add_parser(
        "files", help="shared file library of my tenant "
                      "(list/upload/download/delete)")
    files_sub = p_files.add_subparsers(dest="files_command", required=True)
    p = files_sub.add_parser("list", parents=[common],
                             help="list files + usage + limits (GET /files)")
    p.add_argument("--json", action="store_true",
                   help="print the Hub's JSON payload instead of lines")
    p.set_defaults(fn=cmd_files_list)
    p = files_sub.add_parser(
        "upload", parents=[common],
        help="upload one file (<=25 MiB, type allowlist; Hub enforces)")
    p.add_argument("path", help="local file to upload")
    p.add_argument("--name", default=None,
                   help="display name in the library "
                        "(default: the file's base name)")
    p.set_defaults(fn=cmd_files_upload)
    p = files_sub.add_parser(
        "download", parents=[common],
        help="download one file by id (sha256 verified before writing)")
    p.add_argument("file_id")
    p.add_argument("--out", default=None,
                   help="where to write (default: ./<file name>)")
    p.add_argument("--force", action="store_true",
                   help="overwrite an existing output file")
    p.set_defaults(fn=cmd_files_download)
    p = files_sub.add_parser("delete", parents=[common],
                             help="delete one file by id")
    p.add_argument("file_id")
    p.set_defaults(fn=cmd_files_delete)
    p = sub.add_parser("secrets",
                       help="secret vault: list names granted to me, or "
                            "get one value to stdout (never logged)")
    secrets_sub = p.add_subparsers(dest="secrets_command", required=True)
    sp = secrets_sub.add_parser(
        "list", parents=[common],
        help="print names of secrets granted to me")
    sp.add_argument("--json", action="store_true",
                    help="print the Hub's JSON payload instead of names")
    sp.set_defaults(fn=cmd_secrets_list)
    sp = secrets_sub.add_parser(
        "get", parents=[common],
        help="print one granted secret's value to stdout")
    sp.add_argument("name")
    sp.set_defaults(fn=cmd_secrets_get)
    p = sub.add_parser(
        "memory", help="shared memory library: shared layer + my own "
                       "private/ephemeral (default private, shared is "
                       "explicit; important shared waits for user confirm)")
    memory_sub = p.add_subparsers(dest="memory_command", required=True)
    mp = memory_sub.add_parser("list", parents=[common],
                               help="list memories visible to me")
    mp.add_argument("--layer", choices=("shared", "private", "ephemeral"))
    mp.add_argument("--category")
    mp.add_argument("--q")
    mp.add_argument("--include-archived", action="store_true")
    mp.add_argument("--json", action="store_true")
    mp.set_defaults(fn=cmd_memory_list)
    mp = memory_sub.add_parser("add", parents=[common],
                               help="write one memory (default private)")
    mp.add_argument("title")
    mp.add_argument("content")
    mp.add_argument("--layer", choices=("shared", "private", "ephemeral"))
    mp.add_argument("--category")
    mp.add_argument("--source")
    mp.add_argument("--task-id")
    mp.add_argument("--important", action="store_true")
    mp.add_argument("--valid-until")
    mp.set_defaults(fn=cmd_memory_add)
    mp = memory_sub.add_parser("get", parents=[common],
                               help="read one memory")
    mp.add_argument("memory_id")
    mp.set_defaults(fn=cmd_memory_get)
    mp = memory_sub.add_parser("update", parents=[common],
                               help="edit my own memory")
    mp.add_argument("memory_id")
    mp.add_argument("--title")
    mp.add_argument("--content")
    mp.add_argument("--category")
    mp.add_argument("--source")
    mp.add_argument("--layer", choices=("shared", "private", "ephemeral"))
    mp.add_argument("--task-id")
    mp.add_argument("--valid-until")
    mp.set_defaults(fn=cmd_memory_update)
    mp = memory_sub.add_parser("delete", parents=[common],
                               help="delete my own memory")
    mp.add_argument("memory_id")
    mp.set_defaults(fn=cmd_memory_delete)
    mp = memory_sub.add_parser("revisions", parents=[common],
                               help="version history of one memory")
    mp.add_argument("memory_id")
    mp.set_defaults(fn=cmd_memory_revisions)
    mp = memory_sub.add_parser("rollback", parents=[common],
                               help="restore an earlier version")
    mp.add_argument("memory_id")
    mp.add_argument("version", type=int)
    mp.set_defaults(fn=cmd_memory_rollback)
    mp = memory_sub.add_parser(
        "undo", parents=[common],
        help="undo my latest effective write in chain order")
    mp.add_argument("memory_id")
    mp.add_argument("--op-id", default="")
    mp.set_defaults(fn=cmd_memory_undo)
    mp = memory_sub.add_parser(
        "ops", parents=[common],
        help="write journal trace of my memory")
    mp.add_argument("memory_id")
    mp.set_defaults(fn=cmd_memory_ops)
    mp = memory_sub.add_parser(
        "archive-task", parents=[common],
        help="archive (or --destroy) my ephemeral context for a task")
    mp.add_argument("task_id")
    mp.add_argument("--destroy", action="store_true")
    mp.set_defaults(fn=cmd_memory_archive_task)
    ip = sub.add_parser(
        "identity", parents=[common],
        help="my Hub-stored identity + assembled identity packet")
    ip.set_defaults(fn=cmd_identity)
    dp = sub.add_parser(
        "digest", parents=[common],
        help="daily-tier batched digest summary + due flag")
    dp.set_defaults(fn=cmd_digest)
    dcp = sub.add_parser(
        "digest-collect", parents=[common],
        help="claim the daily batch once (batched -> delivered)")
    dcp.set_defaults(fn=cmd_digest_collect)
    arp = sub.add_parser(
        "adapter-result", parents=[common],
        help="post a daily-batch result back for one run")
    arp.add_argument("run_id")
    arp.add_argument("result")
    arp.set_defaults(fn=cmd_adapter_result)
    args = parser.parse_args(argv)

    if args.command == "redeem":
        return args.fn(args)
    resolve_identity(args.state)
    missing = [name for name, value in
               (("FLEET_AGENT_ID", AGENT_ID), ("FLEET_AGENT_KEY", AGENT_KEY))
               if not value]
    if missing:
        print(f"agent_connect: set {' and '.join(missing)} in the environment "
              f"or redeem a connect string into {args.state} "
              "(the key never goes on the command line)", file=sys.stderr)
        return 2
    return args.fn(args)


