def _load_system_prompt(args: argparse.Namespace) -> str:
    if args.system_prompt_file:
        with open(args.system_prompt_file, encoding="utf-8") as fh:
            text = fh.read().strip()
        if text:
            return text
    if args.system_prompt:
        return args.system_prompt
    return DEFAULT_SYSTEM_PROMPT


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="24/7 Hubay <-> Gemini resident bridge (wraps agent_connect.py watch)."
    )
    p.add_argument(
        "--state",
        default=os.environ.get("HUBAY_BRIDGE_STATE", DEFAULT_STATE),
        help="Path to agent_connect.py state JSON file (0600).",
    )
    p.add_argument(
        "--agent-connect",
        default=DEFAULT_AGENT_CONNECT,
        help="Path to fleet-kit/scripts/agent_connect.py.",
    )
    p.add_argument(
        "--backend",
        choices=("cli", "api", "agy"),
        default=os.environ.get("GEMINI_BRIDGE_BACKEND", "agy"),
        help="Gemini execution backend: 'agy' (Antigravity CLI, Google AI "
        "Pro/Ultra), 'cli' (Gemini CLI), or 'api' (GEMINI_API_KEY).",
    )
    p.add_argument(
        "--model",
        default=os.environ.get("GEMINI_BRIDGE_MODEL", ""),
        help="Model name (optional for cli; defaults to gemini-3.6-flash for api).",
    )
    p.add_argument(
        "--gemini-bin",
        default=os.environ.get("GEMINI_CLI_BIN", "gemini"),
        help="Gemini CLI executable name/path when --backend cli.",
    )
    p.add_argument(
        "--agy-bin",
        default=os.environ.get("AGY_BIN", "agy"),
        help="Antigravity CLI executable name/path when --backend agy.",
    )
    p.add_argument(
        "--cwd",
        default=os.environ.get("GEMINI_BRIDGE_CWD", ""),
        help="Dedicated empty working directory for Gemini CLI. "
        "Default: a fresh temporary directory.",
    )
    p.add_argument(
        "--timeout",
        type=int,
        default=int(os.environ.get("GEMINI_BRIDGE_TIMEOUT", "180")),
        help="Per-reply generation timeout in seconds.",
    )
    p.add_argument(
        "--wait",
        type=int,
        default=25,
        help="Long-poll wait seconds passed to agent_connect.py watch.",
    )
    p.add_argument(
        "--max-history",
        type=int,
        default=12,
        help="Max recent task messages included in prompt.",
    )
    p.add_argument(
        "--dead-letter",
        default=os.environ.get("HUBAY_BRIDGE_DEAD_LETTER", ""),
        help="JSONL dead-letter path (default: <state>.dead-letter.jsonl).",
    )
    p.add_argument(
        "--system-prompt",
        default="",
        help="Inline system instruction prepended to each prompt.",
    )
    p.add_argument(
        "--system-prompt-file",
        default=os.environ.get("GEMINI_BRIDGE_SYSTEM_PROMPT_FILE", ""),
        help="File containing system instruction prepended to each prompt.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate replies without posting or ACKing them.",
    )
    p.add_argument(
        "--reply-on-error",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Post a fallback notice on failure (default: true).",
    )
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        system_prompt = _load_system_prompt(args)
    except OSError as exc:
        _log("config_error", detail=f"system prompt unreadable: {exc}")
        return 2
    self_agent_id = load_self_agent_id(args.state)
    if not self_agent_id:
        _log(
            "config_error",
            detail="agent_id missing from state/FLEET_AGENT_ID; refusing to start",
        )
        return 2
    dead_letter_path = args.dead_letter or (args.state + ".dead-letter.jsonl")
    seen = BoundedSeenSet()
    temp_cwd: tempfile.TemporaryDirectory[str] | None = None

    if args.backend == "api":
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            _log("config_error", detail="GEMINI_API_KEY is required for --backend api")
            return 2
        model = args.model or DEFAULT_MODEL

        def generate_fn(prompt: str) -> str:
            return call_gemini_api(
                prompt, api_key=api_key, model=model, timeout=args.timeout
            )

    else:
        cli_cwd = args.cwd
        if cli_cwd:
            if not os.path.isdir(cli_cwd):
                _log("config_error", detail=f"Gemini CLI cwd does not exist: {cli_cwd}")
                return 2
        else:
            temp_cwd = tempfile.TemporaryDirectory(prefix="hubay-gemini-bridge-")
            cli_cwd = temp_cwd.name

        if args.backend == "agy":
            def generate_fn(prompt: str) -> str:
                return call_antigravity_cli(
                    prompt,
                    agy_bin=args.agy_bin,
                    model=args.model,
                    cwd=cli_cwd,
                    timeout=args.timeout,
                )
        else:
            def generate_fn(prompt: str) -> str:
                return call_gemini_cli(
                    prompt,
                    gemini_bin=args.gemini_bin,
                    model=args.model,
                    cwd=cli_cwd,
                    timeout=args.timeout,
                )

    stop_requested = False
    child_holder: list[subprocess.Popen[str] | None] = [None]

    def _handle_stop(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True
        child = child_holder[0]
        if child is not None and child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    backoff = 1.0
    _log(
        "starting",
        agent_id=self_agent_id,
        backend=args.backend,
        state=args.state,
        dead_letter=dead_letter_path,
    )
    try:
        while not stop_requested:
            watch_cmd = [
                sys.executable,
                args.agent_connect,
                "watch",
                "--state",
                args.state,
                "--loop",
                "--wait",
                str(args.wait),
            ]
            try:
                child = subprocess.Popen(
                    watch_cmd,
                    stdout=subprocess.PIPE,
                    stderr=sys.stderr,
                    text=True,
                    bufsize=1,
                )
            except OSError as exc:
                _log(
                    "watcher_start_failed",
                    error=f"{type(exc).__name__}:{exc}"[:240],
                    retry_in_seconds=backoff,
                )
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue
            child_holder[0] = child
            assert child.stdout is not None
            got_valid_line = False
            for line in child.stdout:
                if stop_requested:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    batch = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(batch, dict):
                    continue
                got_valid_line = True
                backoff = 1.0
                try:
                    process_batch(
                        batch,
                        self_agent_id=self_agent_id,
                        seen=seen,
                        agent_connect_path=args.agent_connect,
                        state_path=args.state,
                        generate_fn=generate_fn,
                        system_prompt=system_prompt,
                        max_history=args.max_history,
                        dry_run=args.dry_run,
                        reply_on_error=args.reply_on_error,
                        dead_letter_path=dead_letter_path,
                    )
                except Exception as exc:  # process_batch isolates events too
                    _log(
                        "batch_failed",
                        error=f"{type(exc).__name__}:{exc}"[:240],
                    )

            rc = child.wait()
            child_holder[0] = None
            if stop_requested:
                break
            _log(
                "watcher_exited",
                rc=rc,
                retry_in_seconds=backoff,
                had_output=got_valid_line,
            )
            time.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
    finally:
        if temp_cwd is not None:
            temp_cwd.cleanup()

    _log("stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
