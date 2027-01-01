  async function boot() {
    $("auth-view").classList.add("hidden");
    $("workspace-view").classList.remove("hidden");
    $("logout-btn").classList.remove("hidden");
    await refreshAll();
    startSseLoop();
  }

  function logout() {
    $("secret-value").value = "";
    $("secret-name").value = "";
    secretsCache = null;
    if (sessionActive) {
      fetch("/auth/session", { method: "DELETE",
        headers: { "X-Octopus-CSRF": csrfToken } }).catch(() => {});
    }
    apiKey = "";
    csrfToken = "";
    sessionActive = false;
    taskMessagesEtagCache.clear();
    localStorage.removeItem(KEY_STORAGE);
    if (sseAbort) sseAbort.abort();
    closeCmdk();
    $("workspace-view").classList.add("hidden");
    $("logout-btn").classList.add("hidden");
    $("auth-view").classList.remove("hidden");
    setStatus("warn", "未连接");
  }

  $("login-btn").onclick = async () => {
    const val = $("api-key-input").value.trim();
    if (!val) return;
    apiKey = val;
    $("auth-err").textContent = "";
    try {
      const res = await fetch("/auth/session", { method: "POST",
        headers: { "X-API-Key": apiKey, "X-Octopus-CSRF": "bootstrap" } });
      if (!res.ok) throw new Error("登录失败");
      csrfToken = (await res.json()).csrf_token || "";
      sessionActive = true;
      apiKey = "";
      await clearCredentialStorage();
      await boot();
      toast("登录成功", "ok");
    } catch (e) {
      apiKey = "";
      $("auth-err").textContent = e.message || "登录失败";
      toast(e.message || "登录失败", "err");
    }
  };
  $("logout-btn").onclick = logout;

  $("chat-send-btn").onclick = async () => {
    const text = $("chat-input").value.trim();
    if (!text || !currentChatId) return;
    $("chat-send-btn").disabled = true;
    try {
      await api(`/group-chats/${encodeURIComponent(currentChatId)}/messages`, {
        method: "POST",
        body: JSON.stringify({
          text,
          mentions: Array.from(selectedMentions),
          client_idempotency_key: `pwa-${Date.now()}-${Math.random().toString(16).slice(2)}`,
        }),
      });
      $("chat-input").value = "";
      await loadChatTimeline();
    } catch (e) {
      toast("发送失败: " + (e.message || e), "err");
    } finally {
      $("chat-send-btn").disabled = false;
    }
  };

  $("create-task-btn").onclick = async () => {
    const title = $("new-task-title").value.trim();
    const agent_id = $("new-task-agent").value;
    if (!title || !agent_id) return;
    try {
      const t = await api("/tasks", {
        method: "POST",
        body: JSON.stringify({ agent_id, title, body: title }),
      });
      $("new-task-title").value = "";
      await loadTasks();
      await selectTask(t);
      toast("已派单: " + title, "ok");
    } catch (e) {
      toast("派单失败: " + (e.message || e), "err");
    }
  };


  const SYSTEM_SECRET_HEADS = new Set(["connector", "connector-tombstone", "connector-cleared"]);
  let secretsCache = null;
  let secretSaving = false;

  function isSystemSecret(name) {
    const parts = String(name || "").split(".");
    return parts.length === 3 && parts[1] && parts[2] && SYSTEM_SECRET_HEADS.has(parts[0]);
  }

  function secretMsg(text, isErr) {
    const el = $("secret-msg");
    el.textContent = text || "";
    el.style.color = isErr ? "var(--err)" : "var(--muted)";
    if (text && isErr) toast(text, "err");
    else if (text && (text.startsWith("已存") || text.startsWith("已删除"))) toast(text, "ok");
  }

  function renderSecretAgents() {
    const box = $("secret-agents");
    box.textContent = "";
    for (const a of agentsCache) {
      const label = document.createElement("label");
      label.className = "chip";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = a.agent_id;
      cb.style.width = "auto";
      label.append(cb, document.createTextNode(" " + a.agent_id));
      box.appendChild(label);
    }
  }

  function renderSecrets() {
    const grid = $("secrets-list");
    grid.textContent = "";
    for (const m of (secretsCache || [])) {
      const card = document.createElement("div");
      card.className = "card";
      const h3 = document.createElement("h3");
      const nameSpan = document.createElement("span");
      nameSpan.textContent = m.name;
      h3.appendChild(nameSpan);
      const system = isSystemSecret(m.name);
      if (system) {
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = "系统记录";
        h3.appendChild(badge);
      } else if (m.expired) {
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.style.color = "var(--err)";
        badge.textContent = "已过期";
        h3.appendChild(badge);
      }
      const kv = document.createElement("div");
      kv.className = "kv";
      const grants = (m.agent_ids && m.agent_ids.length > 0)
        ? m.agent_ids.join(", ")
        : (m.name === "octopus-wake-smtp" ? "无 (仅 Hub 内部使用)" : "无授权");
      const expiry = m.expires_at
        ? `过期: ${String(m.expires_at).slice(0, 19)} (剩 ${m.days_remaining} 天)`
        : "不过期";
      kv.textContent = `授权: ${grants} | 更新: ${String(m.updated_at || "-").slice(0, 19)} | ${expiry}`;
      card.append(h3, kv);
      if (!system) {
        const del = document.createElement("button");
        del.type = "button";
        del.className = "btn";
        del.style.marginTop = "8px";
        del.textContent = "删除";
        wireDeletePress(del, m.name);
        card.appendChild(del);
      }
      grid.appendChild(card);
    }
  }

  async function loadSecrets() {
    try {
      secretsCache = await api("/secrets");
      renderSecrets();
      $("secret-save-btn").disabled = secretSaving;
    } catch (e) {
      secretsCache = null;
      $("secret-save-btn").disabled = true;
      secretMsg("密钥列表加载失败, 表单已禁用: " + (e.message || e), true);
    }
  }

  // Two-step inline confirm: native dialog calls can be
  // suppressed by the browser (automation, "prevent dialogs"),
  // which made delete clicks silently do nothing.
  // B-REPEAT-K1b press-identity model: every pointerdown and every
  // non-repeat Enter/Space keydown starts a new pressId; arming
  // records the pressId that triggered it, and confirming requires
  // a different pressId plus dwell >=400ms. A held key repeats
  // activations under the same pressId, so it can never confirm,
  // whatever the input mix or event order (mouse/Space/touch arm
  // followed by Enter confirms on the first Enter). No released
  // flag and no repeat special case.
  let autoPressSeq = 0;
  function wireDeletePress(del, name) {
    let pressSeq = 0;
    del.onpointerdown = () => {
      del.dataset.pressId = String(++pressSeq);
    };
    del.onkeydown = (e) => {
      if (!e.repeat && (e.key === "Enter" || e.key === " ")) {
        del.dataset.pressId = String(++pressSeq);
      }
    };
    del.onclick = () => armDelete(del, name);
  }

  function armDelete(btn, name) {
    // Activations with no preceding press (synthetic/assistive
    // click) each count as their own press; a held-key stream
    // always carries the pressId from its initial keydown.
    const pressId = btn.dataset.pressId || ("auto" + (++autoPressSeq));
    if (btn.dataset.armed === "1") {
      const armedAt = Number(btn.dataset.armedAt);
      if (!Number.isFinite(armedAt) || armedAt <= 0) {
        btn.dataset.armed = "";
        btn.textContent = "删除";
        btn.style.color = "";
        clearTimeout(btn._deleteRevertTimer);
        return;
      }
      // Confirm gate: a different press than the arming press and
      // dwell >=400ms since arming / the last blocked activation.
      // A blocked activation resets the dwell clock and restarts
      // the 5s revert timer, so a held-key repeat stream can
      // never cross the gate and the armed state does not expire
      // under a blocked confirm attempt.
      if (pressId === btn.dataset.armPressId
          || Date.now() - armedAt < 400) {
        // The blocked press becomes the press a confirm must
        // differ from, so its own repeat stream stays blocked
        // even after a >400ms initial repeat delay.
        btn.dataset.armPressId = pressId;
        btn.dataset.armedAt = String(Date.now());
        restartDeleteRevert(btn);
        return;
      }
      btn.dataset.armed = "";
      clearTimeout(btn._deleteRevertTimer);
      deleteSecret(btn, name);
      return;
    }
    btn.dataset.armed = "1";
    btn.dataset.armPressId = pressId;
    btn.dataset.armedAt = String(Date.now());
    btn.textContent = "确认删除? 不可恢复";
    btn.style.color = "var(--err)";
    secretMsg(`再点一次确认删除 ${name}`);
    restartDeleteRevert(btn);
  }

  function restartDeleteRevert(btn) {
    clearTimeout(btn._deleteRevertTimer);
    btn._deleteRevertTimer = setTimeout(() => {
      if (btn.dataset.armed === "1") {
        btn.dataset.armed = "";
        btn.textContent = "删除";
        btn.style.color = "";
      }
    }, 5000);
  }

  async function deleteSecret(btn, name) {
    btn.disabled = true;
    btn.textContent = "删除中...";
    try {
      await api(`/secrets/${encodeURIComponent(name)}`, { method: "DELETE" });
      secretMsg(`已删除 ${name}`);
      await loadSecrets();
    } catch (e) {
      btn.disabled = false;
      btn.textContent = "删除";
      btn.style.color = "";
      secretMsg("删除失败: " + (e.message || e), true);
    }
  }

  $("secret-save-btn").onclick = async () => {
    const name = $("secret-name").value.trim();
    const valueInput = $("secret-value");
    const value = valueInput.value;
    valueInput.value = "";
    if (!name || !value) { secretMsg("名称和值都要填 (值已清空, 请重粘)", true); return; }
    if (isSystemSecret(name)) { secretMsg("系统记录名不许手工存: " + name, true); return; }
    const btn = $("secret-save-btn");
    secretSaving = true;
    btn.disabled = true;
    try {
      await loadSecrets();
      if (!secretsCache) { secretMsg("列表刷新失败, 未保存, 请重粘值再试", true); return; }
      const exists = secretsCache.some((m) => m.name === name);
      const body = { name, value };
      if (!exists) {
        body.agent_ids = Array.from(
          document.querySelectorAll("#secret-agents input:checked")).map((cb) => cb.value);
      }
      const meta = await api("/secrets", { method: "POST", body: JSON.stringify(body) });
      const grants = (meta.agent_ids && meta.agent_ids.length > 0)
        ? meta.agent_ids.join(", ") : "无授权";
      let text = `已存 ${meta.name}, 授权实况: ${grants}`;
      if (!exists && meta.created === false) {
        text += " (警告: 预期新建但服务器说已存在, 授权按原有保留)";
      }
      secretMsg(text);
      $("secret-name").value = "";
      await loadSecrets();
    } catch (e) {
      secretMsg("保存失败 (值已清空, 请重粘): " + (e.message || e), true);
    } finally {
      secretSaving = false;
      btn.disabled = !secretsCache;
    }
  };
  $("refresh-secrets-btn").onclick = loadSecrets;
  async function loadBilling() {
    const status = $("billing-status"), wrap = $("billing-plans");
    try {
      const data = await api("/billing/plans");
      status.textContent = data.billing_enabled
        ? "收款已开放 (" + data.mode + ")"
        : "收款未开放, 暂不能购买";
      wrap.replaceChildren();
      for (const p of data.plans) {
        const card = document.createElement("div");
        const btn = document.createElement("button");
        btn.className = "btn primary"; btn.type = "button";
        btn.textContent = p.plan === "monthly" ? "月付" : "年付";
        btn.disabled = !data.billing_enabled || !data.channels.stripe || !p.stripe_price_configured;
        btn.onclick = async () => {
          btn.disabled = true;
          try {
            const out = await api("/billing/checkout-session", {
              method: "POST",
              body: JSON.stringify({plan: p.plan,
                success_url: location.origin + "/?billing=success",
                cancel_url: location.origin + "/?billing=cancel",
                idempotency_key: crypto.randomUUID()}),
            });
            if (out.url) location.href = out.url;
            else { status.textContent = "下单失败: 无跳转地址"; toast(status.textContent, "err"); }
          } catch (e) { status.textContent = "下单失败: " + e.message; toast(status.textContent, "err"); }
          btn.disabled = false;
        };
        card.appendChild(btn); wrap.appendChild(card);
      }
    } catch (e) { status.textContent = "加载失败: " + e.message; toast(status.textContent, "err"); }
  }


  $("refresh-chats-btn").onclick = loadChats;
  $("refresh-tasks-btn").onclick = loadTasks;
  $("chat-back-btn").onclick = () => $("chats-split").classList.remove("detail-open");
  $("task-back-btn").onclick = () => $("tasks-split").classList.remove("detail-open");


  // --- Sonner-style toast + cmdk palette + number-flow (native) ---
  function toast(msg, kind) {
    const t = document.createElement("div");
    t.className = "toast" + (kind ? " " + kind : ""); t.textContent = msg;
    $("toast-stack").appendChild(t);
    setTimeout(() => t.remove(), 3600);
  }
  function numberFlow(el, to) {
    const from = Number(el.dataset.v || 0); el.dataset.v = to;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) { el.textContent = to; return; }
    const t0 = performance.now();
    (function step(t) { const k = Math.min(1, (t - t0) / 500);
      el.textContent = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(step); })(t0);
  }
  const CMDK = [["群聊","chats"],["任务","tasks"],["成员与设备","fleet"],["密钥库","secrets"],["订阅","billing"]];
  let cmdkSel = 0;
  function cmdkAuthed() { return !$("workspace-view").classList.contains("hidden"); }
  function paintCmdkSel() {
    document.querySelectorAll(".cmdk-item").forEach((d, i) =>
      d.classList.toggle("sel", i === cmdkSel));
  }
  function renderCmdk(q) {
    const list = $("cmdk-list"); list.innerHTML = "";
    const items = CMDK.filter(([n]) => n.includes(q));
    cmdkSel = Math.min(cmdkSel, Math.max(0, items.length - 1));
    items.forEach(([n, tab], i) => {
      const d = document.createElement("div");
      d.className = "cmdk-item";
      d.innerHTML = "<span></span><kbd>Enter</kbd>"; d.firstChild.textContent = n;
      d.onmouseenter = () => { cmdkSel = i; paintCmdkSel(); };
      d.onclick = () => {
        if (!cmdkAuthed()) { closeCmdk(); return; }
        closeCmdk(); document.querySelector(`nav.bottom-nav button[data-tab="${tab}"]`).click();
      };
      list.appendChild(d);
    });
    paintCmdkSel();
  }
  function closeCmdk() { $("cmdk").classList.remove("open"); cmdkSel = 0; }
  document.addEventListener("keydown", (e) => {
    const open = $("cmdk").classList.contains("open");
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      if (!cmdkAuthed()) return;
      e.preventDefault(); $("cmdk").classList.add("open");
      cmdkSel = 0;
      $("cmdk-input").value = ""; renderCmdk(""); $("cmdk-input").focus();
    } else if (e.key === "Escape") closeCmdk();
    else if (open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      const n = document.querySelectorAll(".cmdk-item").length;
      if (n > 0) {
        cmdkSel = (cmdkSel + (e.key === "ArrowDown" ? 1 : -1) + n) % n;
        paintCmdkSel();
      }
    } else if (e.key === "Enter" && open) {
      if (!cmdkAuthed()) { closeCmdk(); return; }
      const sel = document.querySelector(".cmdk-item.sel"); if (sel) sel.click();
    }
  });
  $("cmdk-input").addEventListener("input", (e) => { cmdkSel = 0; renderCmdk(e.target.value.trim()); });
  $("cmdk").addEventListener("click", (e) => { if (e.target.id === "cmdk") closeCmdk(); });

  document.querySelectorAll("nav.bottom-nav button").forEach((btn) => {
    btn.onclick = () => {
     const apply = () => {
      document.querySelectorAll("nav.bottom-nav button").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $("tab-" + btn.dataset.tab).classList.add("active");
      if (btn.dataset.tab === "billing") loadBilling();
      if (btn.dataset.tab === "secrets") {
        if (agentsCache.length === 0) loadAgentsAndRunners().then(renderSecretAgents);
        else renderSecretAgents();
        loadSecrets();
      } else {
        $("secret-value").value = "";
      }
     };
     if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches)
       document.startViewTransition(apply); else apply();
    };
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  (async () => {
    try {
      const res = await fetch("/auth/session");
      if (res.ok) {
        csrfToken = (await res.json()).csrf_token || "";
        sessionActive = true;
        await boot();
        return;
      }
    } catch (_) {}
    if (apiKey) {
      try { await exchangeLegacyKey(); await boot(); }
      catch (_) { /* exchange failed: storage retained, retry on reload */ }
    }
  })();
})();
