// popup 拆分 (move-only): popup-realtime.js 域, 由 popup.js 按域逐字拆出。
import { FALLBACK_POLL_INTERVAL_MS, STREAM_FALLBACK_AFTER_MS, TAB_NAMES, pollBadgeEl, refreshDebounce, sseBtn, state, tabButtons, tabPanels } from './popup-core.js';
import { EventStream } from './events.js';
import { refreshAgents } from './popup-agents.js';
import { refreshApprovals } from './popup-approvals.js';
import { refreshConnectors } from './popup-connectors.js';
import { conv } from './popup-conv.js';
import { pairingText } from './popup-settings.js';
import { refreshTasks } from './popup-tasks.js';

/* ---------------- SSE 状态按钮 (§4.9) ---------------- */

export const SSE_VIEW = {
  connected: ['已连接', 'ok'],
  connecting: ['重连中', 'warn'],
  disconnected: ['已断开', 'bad'],
  error: ['已断开', 'bad'],
};
export function renderSseButton() {
  if (!sseBtn) return;
  const [label, cls] = SSE_VIEW[state.streamStatus] || SSE_VIEW.disconnected;
  sseBtn.className = `sse-btn sse-${cls}`;
  sseBtn.querySelector('.sse-label').textContent = `SSE ${label}`;
  sseBtn.title = '真实连接状态';
}

export function updatePollBadge() {
  if (pollBadgeEl) pollBadgeEl.classList.toggle('hidden', !state.fallbackPolling);
}


/* ---------------- Polling (仅 SSE 回退用) ---------------- */

export const REFRESHERS = {
  agents: refreshAgents,
  connectors: refreshConnectors,
  tasks: refreshTasks,
  approvals: refreshApprovals,
};

export function stopPolling() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  if (state.fallbackTimer) {
    clearTimeout(state.fallbackTimer);
    state.fallbackTimer = null;
  }
  state.fallbackPolling = false;
}

export function stopFallbackPolling() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  state.fallbackPolling = false;
  updatePollBadge();
}

export function startFallbackPolling() {
  if (state.fallbackPolling) return;
  const refresher = REFRESHERS[state.activeTab];
  if (!refresher) return;
  state.fallbackPolling = true;
  // §4.9 例外 2: SSE 断开超 30s 后才启用, 间隔 30s, UI 标"离线-轮询中"。
  state.pollTimer = setInterval(refresher, FALLBACK_POLL_INTERVAL_MS);
  updatePollBadge();
}

// 切 tab 只立即刷新一次; 定时轮询仅在 SSE 断开超阈值时作回退,
// 平时不跑 (原先每 tab 5-10s 的定时轮询已由事件驱动取代)。
export function startPollingFor(tabName) {
  stopFallbackPolling();
  const refresher = REFRESHERS[tabName];
  if (!refresher) return;
  refresher();
  if (state.fallbackDue) startFallbackPolling();
}

/* ---------------- Realtime events ---------------- */

// 300ms 防抖定向刷新: 只刷当前 tab、批准角标, 以及打开着的会话。
export function scheduleRefresh(name) {
  if (name !== state.activeTab && name !== 'approvals' && !(name === 'agents' && conv.agentId)) return;
  clearTimeout(refreshDebounce[name]);
  refreshDebounce[name] = setTimeout(() => {
    delete refreshDebounce[name];
    const refresher = REFRESHERS[name];
    if (refresher) refresher();
  }, 300);
}

export function handleHubEvent(event) {
  const type = event && event.type ? String(event.type) : '';
  const resync = type === 'resync';
  const taskish = type.startsWith('task.') || type.startsWith('artifact.') || type.startsWith('session.');
  if (resync || taskish) scheduleRefresh('tasks');
  if (resync || type.startsWith('approval.')) scheduleRefresh('approvals');
  if (resync || type.startsWith('agent.') || type.startsWith('task.') || type.startsWith('approval.')) {
    scheduleRefresh('agents');
  }
  if (resync || type.startsWith('connector.')) scheduleRefresh('connectors');
}

export function handleStreamStatus(status) {
  state.streamStatus = status;
  renderSseButton();
  const pairingEl = document.getElementById('pairingText');
  if (pairingEl) {
    pairingEl.textContent = pairingText();
    pairingEl.title = pairingText();
  }
  state.streamLive = status === 'connected';
  if (state.streamLive) {
    state.fallbackDue = false;
    if (state.fallbackTimer) {
      clearTimeout(state.fallbackTimer);
      state.fallbackTimer = null;
    }
    stopFallbackPolling();
    return;
  }
  // disconnected / error: 30s 内恢复就不打扰用户; 超时仍未恢复才启用轮询回退。
  // PR #51 P2-6: 截止时间从首次断开算起, 直到流重连 (connected 分支清掉);
  // 反复 disconnected/connecting 不重启定时器, 回退不会被退避拖到 ~60s。
  if (state.fallbackDue || state.fallbackTimer) return;
  state.fallbackTimer = setTimeout(() => {
    state.fallbackTimer = null;
    if (!state.streamLive) {
      state.fallbackDue = true;
      startFallbackPolling();
    }
  }, STREAM_FALLBACK_AFTER_MS);
}

export function startEventStream(baseUrl, apiKey) {
  if (state.eventStream || !baseUrl || !apiKey) return;
  state.eventStream = new EventStream({
    baseUrl,
    apiKey,
    onEvent: handleHubEvent,
    onStatus: handleStreamStatus,
  });
  state.eventStream.connect();
}

export function stopEventStream() {
  if (state.eventStream) {
    state.eventStream.disconnect();
    state.eventStream = null;
  }
  state.streamLive = false;
  state.fallbackDue = false;
}


export function activateTab(target) {
  if (!TAB_NAMES.includes(target)) return;
  state.activeTab = target;
  tabButtons.forEach((b) => b.classList.toggle('active', b.dataset.tab === target));
  tabPanels.forEach((panel) => {
    panel.classList.toggle('active', panel.dataset.panel === target);
  });
  if (state.hub) startPollingFor(target);
}
