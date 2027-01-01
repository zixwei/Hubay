(() => {
  const KEY_STORAGE = "octopus_tenant_api_key";
  const SEQ_STORAGE = "octopus_last_seq";
  let apiKey = localStorage.getItem(KEY_STORAGE) || "";
  let csrfToken = "";  // memory only, never stored (P2 #q4hrx1)
  let sessionActive = false;
  const IDB_CLOSED_SET = ["octopus", "octopus-pwa", "octopus-cache", "fleet", "agent-fleet"];
  async function clearCredentialStorage() {
    // Exact closed set (v2.5): only these IndexedDB names are deleted;
    // any other database is retained, however similar its name.
    for (const store of [localStorage, sessionStorage]) {
      for (const k of Object.keys(store)) {
        if (/key|token|secret|session/i.test(k)) store.removeItem(k);
      }
    }
    if (window.indexedDB && indexedDB.databases) {
      const dbs = await indexedDB.databases().catch(() => []);
      for (const db of dbs) {
        if (IDB_CLOSED_SET.includes(db.name)) indexedDB.deleteDatabase(db.name);
      }
    }
    if (window.caches) {
      for (const name of await caches.keys()) {
        const cache = await caches.open(name);
        for (const req of await cache.keys()) {
          if (new URL(req.url).pathname.startsWith("/api/")) await cache.delete(req);
        }
      }
    }
    if ("serviceWorker" in navigator) {
      for (const reg of await navigator.serviceWorker.getRegistrations()) {
        await reg.unregister();
      }
    }
  }
  async function exchangeLegacyKey() {
    // Success: session cookie set, then clear storage (old key already
    // revoked server-side). Failure: retain storage, prompt retry.
    const res = await fetch("/auth/session/exchange", {
      method: "POST",
      headers: { "X-API-Key": apiKey, "X-Octopus-CSRF": "bootstrap" },
    });
    if (!res.ok) throw new Error("exchange failed");
    const data = await res.json();
    csrfToken = data.csrf_token || "";
    sessionActive = true;
    apiKey = "";
    await clearCredentialStorage();
  }
  let lastSeq = Number(localStorage.getItem(SEQ_STORAGE) || "0") || 0;
  let sseAbort = null;
  let currentChatId = null;
  let currentTaskId = null;
  let selectedMentions = new Set();
  let agentsCache = [];
  let tasksCache = [];
  let approvalsCache = [];
  // /tasks/{id}/messages ETag cache (path -> {etag, body}):
  // unchanged re-polls send If-None-Match and a 304 reuses the
  // cached list, so only changes pull a body. Memory only;
  // cleared on any write and on logout (identity switch).
  const taskMessagesEtagCache = new Map();

  if (location.hash.startsWith("#key=")) {
    apiKey = decodeURIComponent(location.hash.slice(5));  // memory only
    history.replaceState(null, "", location.pathname + location.search);
  }

  const $ = (id) => document.getElementById(id);

  function setStatus(state, text) {
    const dot = $("sse-dot");
    dot.className = "dot" + (state === "live" ? " live" : state === "err" ? " err" : "");
    $("sse-text").textContent = text;
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    const method = opts.method || "GET";
    if (!sessionActive && apiKey) headers["X-API-Key"] = apiKey;
    if (sessionActive && method !== "GET") {
      headers["X-Octopus-CSRF"] = csrfToken;
    }
    if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    const isTaskMessages = method === "GET" &&
      /^\/tasks\/[^/]+\/messages(\?.*)?$/.test(path);
    const cached = isTaskMessages
      ? taskMessagesEtagCache.get(path) : null;
    if (cached && cached.etag) headers["If-None-Match"] = cached.etag;
    const res = await fetch(path, Object.assign({}, opts, { headers }));
    if (method !== "GET") taskMessagesEtagCache.clear();
    if (res.status === 304 && cached) {
      return JSON.parse(JSON.stringify(cached.body));
    }
    if (res.status === 401) {
      logout();
      throw new Error("API Key 无效或已失效");
    }
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(txt || `HTTP ${res.status}`);
    }
    const data = await res.json();
    if (isTaskMessages) {
      const etag = res.headers.get("etag");
      if (etag) {
        if (taskMessagesEtagCache.size >= 64 &&
            !taskMessagesEtagCache.has(path)) {
          taskMessagesEtagCache.delete(
            taskMessagesEtagCache.keys().next().value);
        }
        // Store a copy: callers may mutate the returned list
        // (optimistic bubble), the cached body must stay the
        // exact server body the ETag identifies.
        taskMessagesEtagCache.set(path, {
          etag, body: JSON.parse(JSON.stringify(data)) });
      } else {
        taskMessagesEtagCache.delete(path);
      }
    }
    return data;
  }

  function makeBubble(sender, timeStr, body) {
    const wrap = document.createElement("div");
    wrap.className = "bubble";
    const head = document.createElement("div");
    head.className = "head";
    const s = document.createElement("span");
    s.textContent = sender || "system";
    const t = document.createElement("span");
    t.className = "time";
    t.textContent = (timeStr || "").slice(11, 19) || timeStr || "";
    head.append(s, t);
    const b = document.createElement("div");
    b.className = "body";
    b.textContent = body || "";
    wrap.append(head, b);
    return wrap;
  }

  // 状态灯 (主人 2026-12-21 定, 与 Windows 端一致): 空闲绿, 运行中黄,
  // 等批准橙, 离线红。派生与 flutter deriveAgentState 同序 (§4.3):
  // PWA 审批只读: 仅状态灯, 决策请到 App 权限页。
  // suspended 离线; pending/有待批准指向自己 等批准 (优先于运行中);
  // 非 active 离线; presence 离线/租约到期 离线; 有 working 任务,
  // 心跳 working/blocked 且 35 分钟内新鲜, 或持有未到期租约 运行中;
  // 其余空闲。时间解析失败不算忙, 不 fail-open。
  function agentDotState(a, tasks, approvals, nowMs) {
    tasks = tasks || tasksCache;
    approvals = approvals || approvalsCache;
    nowMs = nowMs || Date.now();
    const status = String(a.status || "").toLowerCase();
    if (status === "suspended" || status === "unconnected") return "offline";
    const hasPendingApproval = approvals.some(
      (ap) => ap.status === "pending" && ap.target === a.agent_id);
    if (status === "pending" || hasPendingApproval) return "waiting";
    if (status !== "active") return "offline";
    if (a.presence_state === "offline" || a.presence_state === "lease_expired" ||
        (!a.presence_state && a.presence === "offline")) return "offline";
    const truthUnknown = a.presence_state === "stale" ||
      a.presence_state === "unknown" ||
      (a.status_truth && (a.status_truth.freshness === "stale" ||
                          a.status_truth.freshness === "unknown"));
    const hb = String(a.heartbeat_status || "").toLowerCase();
    const hbAt = Date.parse(a.heartbeat_at || "");
    const hbFresh = !Number.isNaN(hbAt) &&
      (nowMs - hbAt) >= -5 * 60 * 1000 && (nowMs - hbAt) <= 35 * 60 * 1000;
    const leaseEnd = Date.parse(a.lease_expires_at || "");
    const hasActiveLease = a.lease_task_id && !Number.isNaN(leaseEnd) &&
      leaseEnd > nowMs;
    const hbFreshIdle = (hb === "idle" || hb === "done") && hbFresh;
    // B1 (wuse #574): consume work_session_state; lease expiry
    // (beat+15m) is unknown even inside the 35m heartbeat window,
    // outranking hbFresh running. Fresh idle / live card lease exempt.
    const sessionLeaseEnd = Date.parse(a.work_session_lease_expires_at || "");
    const sessionUnknown = (hb === "working" || hb === "blocked") &&
      (String(a.work_session_state || "").toLowerCase() === "unknown" ||
       (!Number.isNaN(sessionLeaseEnd) && sessionLeaseEnd <= nowMs));
    if (sessionUnknown && !hbFreshIdle && !hasActiveLease) return "unknown";
    if (tasks.some((t) => t.agent_id === a.agent_id && t.status === "working") &&
        a.presence_state === "online") return "running";
    if ((hb === "working" || hb === "blocked") && hbFresh) return "running";
    if (hasActiveLease) return "running";
    // Work-session lease expired/stale: unknown, never idle; a
    // fresh keepalive (presence online) must not flip it to idle.
    if ((hb === "working" || hb === "blocked") && !hbFresh && !hbFreshIdle)
      return "unknown";
    if (a.lease_task_id && !Number.isNaN(leaseEnd) && leaseEnd <= nowMs &&
        !hbFreshIdle) return "unknown";
    // 状态真实性: 空闲须在线或新鲜 idle/done 心跳作证; 无证据/
    // 过期/未知显未知, 不默认空闲。
    if (a.presence_state === "online" ||
        ((hb === "idle" || hb === "done") && hbFresh)) return "idle";
    if (truthUnknown || (!a.presence_state && !a.presence)) return "unknown";
    return "idle";
  }

  async function loadAgentsAndRunners() {
    agentsCache = await api("/agents");
    const sel = $("new-task-agent");
    sel.textContent = "";
    for (const a of agentsCache) {
      const opt = document.createElement("option");
      opt.value = a.agent_id;
      opt.textContent = `${a.name || a.agent_id} (${a.response_tier_label || a.response_tier || "realtime"})`;
      sel.appendChild(opt);
    }

    let runners = [];
    try {
      const r = await api("/runners");
      runners = r.runners || [];
    } catch (_) {}

    const grid = $("fleet-grid");
    grid.textContent = "";
    for (const a of agentsCache) {
      const card = document.createElement("div");
      card.className = "card";
      const h3 = document.createElement("h3");
      const nameSpan = document.createElement("span");
      nameSpan.textContent = `${a.name || a.agent_id} (@${a.agent_id})`;
      const dotState = agentDotState(a);
      const dot = document.createElement("span");
      dot.className = "agent-dot " + dotState;
      dot.title = { idle: "空闲", running: "运行中", waiting: "等批准", offline: "离线", unknown: "未知" }[dotState];
      nameSpan.prepend(dot);
      const badge = document.createElement("span");
      badge.className = "badge" + (dotState !== "offline" ? " ok" : "");
      badge.textContent = `${a.response_tier_label || a.response_tier || "realtime"} · ${dot.title}`;
      h3.append(nameSpan, badge);
      const kv = document.createElement("div");
      kv.className = "kv";
      const myRunners = runners.filter((r) => r.agent_id === a.agent_id);
      if (myRunners.length > 0) {
        const active = myRunners.find((r) => r.is_active) || myRunners[0];
        kv.textContent = `当前设备: ${active.device_name || active.runner_id} (${active.os_name || "-"}) | 分支: ${active.repo || "-"}#${active.branch || "-"} ${active.commit_sha || ""}`;
      } else {
        kv.textContent = `产品: ${a.product || "-"} | 最近活跃: ${(a.last_seen_at || "-").slice(0, 19)}`;
      }
      card.append(h3, kv);
      grid.appendChild(card);
    }
  }

  async function loadChats() {
    const chats = await api("/group-chats");
    const list = $("chats-list");
    list.textContent = "";
    for (const c of chats) {
      const item = document.createElement("div");
      item.className = "list-item" + (c.chat_id === currentChatId ? " selected" : "");
      const title = document.createElement("div");
      title.className = "title";
      title.textContent = c.name || c.chat_id;
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = `成员: ${(c.agent_ids || []).join(", ")}`;
      item.append(title, meta);
      item.onclick = () => selectChat(c);
      list.appendChild(item);
    }
    if (!currentChatId && chats.length > 0) selectChat(chats[0]);
  }

  async function selectChat(c) {
    currentChatId = c.chat_id;
    $("chats-split").classList.add("detail-open");
    $("chat-title").textContent = `${c.name || c.chat_id} (${(c.agent_ids || []).join(", ")})`;
    selectedMentions.clear();
    const chips = $("mention-chips");
    chips.textContent = "";
    for (const aid of (c.agent_ids || [])) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.textContent = `@${aid}`;
      btn.onclick = () => {
        if (selectedMentions.has(aid)) {
          selectedMentions.delete(aid);
          btn.classList.remove("on");
        } else {
          selectedMentions.add(aid);
          btn.classList.add("on");
        }
      };
      chips.appendChild(btn);
    }
    await loadChatTimeline();
    await loadChatsListSelection();
  }

  async function loadChatsListSelection() {
    const chats = await api("/group-chats");
    const list = $("chats-list");
    list.textContent = "";
    for (const c of chats) {
      const item = document.createElement("div");
      item.className = "list-item" + (c.chat_id === currentChatId ? " selected" : "");
      const title = document.createElement("div");
      title.className = "title";
      title.textContent = c.name || c.chat_id;
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = `成员: ${(c.agent_ids || []).join(", ")}`;
      item.append(title, meta);
      item.onclick = () => selectChat(c);
      list.appendChild(item);
    }
  }

  async function loadChatTimeline() {
    if (!currentChatId) return;
    const data = await api(`/group-chats/${encodeURIComponent(currentChatId)}/timeline?limit=60`);
    const feed = $("chat-feed");
    feed.textContent = "";
    for (const e of (data.entries || [])) {
      const sender = e.sender_agent_id || e.agent_id || e.actor || "主人";
      const text = e.text || (e.payload && e.payload.text) || JSON.stringify(e);
      feed.appendChild(makeBubble(sender, e.created_at, text));
    }
    feed.scrollTop = feed.scrollHeight;
  }

  async function loadApprovals() {
    try {
      const data = await api("/approvals");
      approvalsCache = Array.isArray(data) ? data : (data.approvals || []);
    } catch (_) {
      approvalsCache = [];
    }
  }

  async function loadTasks() {
    const tasks = await api("/tasks");
    tasksCache = tasks;
    numberFlow($("tasks-count"), tasks.length);
    const list = $("tasks-list");
    list.textContent = "";
    for (const t of tasks) {
      const item = document.createElement("div");
      item.className = "list-item" + (t.task_id === currentTaskId ? " selected" : "");
      const title = document.createElement("div");
      title.className = "title";
      title.textContent = t.title || t.task_id;
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = `${t.agent_id} · ${t.status}`;
      item.append(title, meta);
      item.onclick = () => selectTask(t);
      list.appendChild(item);
    }
  }

  async function selectTask(t) {
    currentTaskId = t.task_id;
    $("tasks-split").classList.add("detail-open");
    $("task-title").textContent = `${t.title} (@${t.agent_id} · ${t.status})`;
    const hBox = $("task-handoff-box");
    hBox.textContent = "";
    try {
      const h = await api(`/tasks/${encodeURIComponent(t.task_id)}/handoff?limit=1`);
      if (h.latest) {
        hBox.textContent = `最新交接 [${h.latest.device_name || h.latest.runner_id || "-"}]: ${h.latest.repo || "-"}#${h.latest.branch || "-"} (${h.latest.commit_sha || "-"}) — ${h.latest.next_steps || h.latest.summary}`;
      }
    } catch (_) {}

    const msgs = await api(`/tasks/${encodeURIComponent(t.task_id)}/messages`);
    const feed = $("task-feed");
    feed.textContent = "";
    for (const m of msgs) {
      const txt = (m.payload && m.payload.text) || m.body || JSON.stringify(m.payload || {});
      feed.appendChild(makeBubble(`${m.sender_agent_id} (${m.event_type})`, m.created_at, txt));
    }
    feed.scrollTop = feed.scrollHeight;
  }

  async function refreshAll() {
    // 先缓存 tasks/approvals 再渲染成员卡, 状态灯派生才有完整输入。
    await Promise.all([loadChats(), loadTasks(), loadApprovals()]);
    await loadAgentsAndRunners();
    if (currentChatId) await loadChatTimeline();
  }

  async function catchupSince() {
    try {
      const data = await api(`/events?since=${lastSeq}&limit=200`);
      const events = data.events || [];
      if (events.length > 0) {
        lastSeq = events[events.length - 1].tenant_seq || lastSeq;
        localStorage.setItem(SEQ_STORAGE, String(lastSeq));
      }
      if (data.resync || events.length > 0) {
        await refreshAll();
      }
    } catch (_) {}
  }

  async function startSseLoop() {
    if (sseAbort) sseAbort.abort();
    while (sessionActive || apiKey) {
      sseAbort = new AbortController();
      try {
        setStatus("warn", `同步中 · seq #${lastSeq}`);
        const res = await fetch(`/events/stream?since=${lastSeq}`, {
          headers: sessionActive ? {} : { "X-API-Key": apiKey },
          signal: sseAbort.signal,
        });
        if (res.status === 401) { logout(); return; }
        if (!res.ok || !res.body) throw new Error("SSE stream unavailable");
        setStatus("live", `实时在线 · seq #${lastSeq}`);

        const reader = res.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const frames = buf.split("\n\n");
          buf = frames.pop() || "";
          for (const frame of frames) {
            if (!frame.trim() || frame.startsWith(":")) continue;
            let evType = "message";
            let evId = null;
            for (const line of frame.split("\n")) {
              if (line.startsWith("id:")) evId = Number(line.slice(3).trim());
              else if (line.startsWith("event:")) evType = line.slice(6).trim();
            }
            if (evId && !Number.isNaN(evId)) {
              lastSeq = Math.max(lastSeq, evId);
              localStorage.setItem(SEQ_STORAGE, String(lastSeq));
              setStatus("live", `实时在线 · seq #${lastSeq}`);
            }
            if (evType === "resync") {
              await refreshAll();
            } else {
              if (currentChatId) await loadChatTimeline();
              await loadTasks();
              await loadAgentsAndRunners();
            }
          }
        }
      } catch (err) {
        if (!sessionActive && !apiKey) return;
        setStatus("err", "断线重连中...");
      }
      await new Promise((r) => setTimeout(r, 2500));
      if (sessionActive || apiKey) await catchupSince();
    }
  }

