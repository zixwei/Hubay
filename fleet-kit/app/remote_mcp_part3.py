def _jsonrpc_ok(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_err(req_id, code: int, message: str):
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _tool_error(req_id, detail: str):
    """Tool-level failure as an MCP isError result (HTTP 200), never a 500."""
    return JSONResponse(
        _jsonrpc_ok(
            req_id,
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {"ok": False, "error": detail},
                            ensure_ascii=False,
                        ),
                    }
                ],
                "isError": True,
            },
        )
    )


@router.get("/mcp")
def remote_mcp_info(request: Request):
    auth = _authenticate(request)
    endpoint = oauth_mcp.resource_url(request)
    if not endpoint:
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        endpoint = f"{proto}://{host}/mcp" if host else "/mcp"
    return {
        "status": "ok",
        "transport": "streamable-http",
        "protocolVersion": PROTOCOL_VERSION,
        "serverInfo": SERVER_INFO,
        "endpoint": endpoint,
        "agent_id": auth.get("agent_id"),
        "tool_count": len(TOOLS_SPEC),
        "emergency_stop": mcp_policy.emergency_stop_active(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/mcp")
async def remote_mcp_rpc(request: Request):
    auth = _authenticate(request)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(_jsonrpc_err(None, -32700, "Parse error"), status_code=400)

    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return JSONResponse(
            _jsonrpc_err(payload.get("id") if isinstance(payload, dict) else None,
                         -32600, "Invalid Request"),
            status_code=400,
        )

    req_id = payload.get("id")
    method = payload.get("method")
    raw_params = payload.get("params")
    if raw_params is None:
        params = {}
    elif not isinstance(raw_params, dict):
        return JSONResponse(_jsonrpc_err(req_id, -32602, "Invalid params"))
    else:
        params = raw_params

    if method == "notifications/initialized":
        return Response(status_code=202)

    if method == "ping":
        return JSONResponse(_jsonrpc_ok(req_id, {}))

    if method == "initialize":
        requested_version = params.get("protocolVersion")
        supported_versions = {"2024-11-05", "2025-03-26", "2025-06-18"}
        negotiated_version = (
            requested_version
            if isinstance(requested_version, str)
            and requested_version in supported_versions
            else PROTOCOL_VERSION
        )
        return JSONResponse(
            _jsonrpc_ok(
                req_id,
                {
                    "protocolVersion": negotiated_version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "Octopus tools act as the authenticated agent identity. "
                        "ChatGPT/Codex call these tools during a session; do not "
                        "poll an inbox waiting for Octopus to wake this session."
                    ),
                },
            )
        )

    if method == "tools/list":
        tools = TOOLS_SPEC
        if auth.get("auth_kind") == "oauth":
            granted = set(auth.get("scopes") or [])
            tools = [
                t for t in TOOLS_SPEC
                if TOOL_POLICIES[t["name"]][0] in granted
            ]
        # Reflect a live emergency stop in the advertised tier instead
        # of the import-time base tier.
        tools = [
            {**t, "_meta": {**t.get("_meta", {}),
                            "octopus/approvalTier": mcp_policy.base_tier(
                                t["name"],
                                read_only=TOOL_POLICIES[t["name"]][1],
                                known=True)}}
            for t in tools
        ]
        return JSONResponse(_jsonrpc_ok(req_id, {"tools": tools}))

    if method == "tools/call":
        tool_name = params.get("name")
        raw_args = params.get("arguments")
        # Only a missing/null arguments means "no arguments"; a falsy
        # non-object ([], "", 0, false) is invalid params, not {}.
        tool_args = {} if raw_args is None else raw_args
        if not isinstance(tool_name, str) or not isinstance(tool_args, dict):
            return JSONResponse(_jsonrpc_err(req_id, -32602, "Invalid params"))
        if auth.get("auth_kind") == "oauth":
            policy = TOOL_POLICIES.get(tool_name)
            if policy is None:
                return JSONResponse(
                    _jsonrpc_err(req_id, -32601, f"unknown tool: {tool_name}")
                )
            required_scope = policy[0]
            if required_scope not in set(auth.get("scopes") or []):
                return JSONResponse(
                    _jsonrpc_err(
                        req_id, -32003,
                        f"insufficient OAuth scope: {required_scope} is required",
                    ),
                    status_code=403,
                    headers={
                        "WWW-Authenticate": oauth_mcp.challenge_header(
                            request, required_scope,
                            error="insufficient_scope",
                        )
                    },
                )
        policy_ctx = {}
        try:
            policy_ctx = _enforce_mcp_policy(tool_name, tool_args, auth)
            data = _call_tool(tool_name, tool_args, auth, policy_ctx)
            if (tool_name == "post_blackboard"
                    and isinstance(data, dict)
                    and data.get("stored") is False
                    and policy_ctx.get("consumed_approval_id")):
                # Duplicate folded into the existing post: no new
                # dispatch happened, so the grant was not spent on
                # any effect and can be retried with a new
                # client_idempotency_key.
                policy_gate.refund_no_effect_confirm(
                    tenant_id=auth["tenant_id"], tool=tool_name,
                    approval_id=policy_ctx["consumed_approval_id"])
            structured = data if isinstance(data, dict) else {"value": data}
            return JSONResponse(
                _jsonrpc_ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"ok": True, "data": data},
                                    ensure_ascii=False,
                                ),
                            }
                        ],
                        "structuredContent": structured,
                        "isError": False,
                    },
                )
            )
        except PolicyDenied as exc:
            return JSONResponse(
                _jsonrpc_ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"ok": False, **exc.payload},
                                    ensure_ascii=False,
                                ),
                            }
                        ],
                        "structuredContent": {"ok": False, **exc.payload},
                        "isError": True,
                    },
                )
            )
        except KeyError as exc:
            policy_gate.burn_confirm(
                tenant_id=auth["tenant_id"], tool=tool_name,
                approval_id=policy_ctx.get("consumed_approval_id"))
            return JSONResponse(_jsonrpc_err(req_id, -32601, str(exc)))
        except group_chat_service.GroupChatNotFound:
            # Unknown, deleted, other-tenant and (for an agent key)
            # non-member chats all read the same, exactly like REST's
            # 404: existence is never leaked, and it is a tool-level
            # isError, not a 500 (#306 B2-R3).
            return _tool_error(req_id, "group chat not found")
        except group_chat_service.GroupChatConflict as exc:
            # Caller-visible state conflicts mirror REST 409 as
            # isError, not 500.
            return _tool_error(req_id, str(exc))
        except (ValueError, HTTPException) as exc:
            policy_gate.burn_confirm(
                tenant_id=auth["tenant_id"], tool=tool_name,
                approval_id=policy_ctx.get("consumed_approval_id"))
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return _tool_error(req_id, str(detail))
        except Exception:
            policy_gate.burn_confirm(
                tenant_id=auth["tenant_id"], tool=tool_name,
                approval_id=policy_ctx.get("consumed_approval_id"))
            raise

    return JSONResponse(_jsonrpc_err(req_id, -32601, f"Method not found: {method}"))
