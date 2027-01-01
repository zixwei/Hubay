// popup 拆分 (move-only): popup-core.js 域, 由 popup.js 按域逐字拆出。

export const unconfiguredEl = document.getElementById('unconfigured');
export const mainEl = document.getElementById('main');
export const openSettingsBtn = document.getElementById('openSettingsBtn');
export const tabButtons = document.querySelectorAll('.tab-btn');
export const tabPanels = document.querySelectorAll('.tab-panel');
export const agentsListEl = document.querySelector('[data-list="agents"]');
export const connectorsListEl = document.querySelector('[data-list="connectors"]');
export const tasksListEl = document.querySelector('[data-list="tasks"]');
export const taskModal = document.getElementById('taskModal');
export const taskForm = document.getElementById('taskForm');
export const newTaskBtn = document.getElementById('newTaskBtn');
export const taskAgentSelect = taskForm.querySelector('select[name="agent_id"]');
export const approvalsListEl = document.querySelector('[data-list="approvals"]');
export const approvalFilterChipsEl = document.querySelector('[data-filter-chips="approvals"]');

// 定样 v3 新增的界面元素。
export const mainSlotEl = document.getElementById('mainSlot');
export const agentSummaryEl = document.getElementById('agentSummary');
export const agentSearchEl = document.getElementById('agentSearch');
export const ctxMenuEl = document.getElementById('ctxMenu');
export const hubAddressEl = document.getElementById('hubAddress');
export const sseBtn = document.getElementById('sseBtn');
export const pollBadgeEl = document.getElementById('pollBadge');
export const paletteBtn = document.getElementById('paletteBtn');
export const refreshBtn = document.getElementById('refreshBtn');
export const settingsBtn = document.getElementById('settingsBtn');
export const userBtn = document.getElementById('userBtn');
export const convViewEl = document.getElementById('convView');
export const convHeaderEl = document.getElementById('convHeader');
export const convTaskEl = document.getElementById('convTask');
export const convMessagesEl = document.getElementById('convMessages');
export const convDispatchEl = document.getElementById('convDispatch');
export const convDispatchCountEl = document.getElementById('convDispatchCount');
export const convDispatchListEl = document.getElementById('convDispatchList');
export const convInputEl = document.getElementById('convInput');
export const convSendBtn = document.getElementById('convSendBtn');
export const convStopBtn = document.getElementById('convStopBtn');
export const convFileBtn = document.getElementById('convFileBtn');
export const convFileInput = document.getElementById('convFileInput');
export const settingsViewEl = document.getElementById('settingsView');
export const settingsBodyEl = document.getElementById('settingsBody');
export const settingsDoneBtn = document.getElementById('settingsDoneBtn');
export const settingsResetBtn = document.getElementById('settingsResetBtn');
export const updateModalEl = document.getElementById('updateModal');
export const updateTitleEl = document.getElementById('updateTitle');
export const updateNotesEl = document.getElementById('updateNotes');
export const updateStatusEl = document.getElementById('updateStatus');
export const updateDownloadBtn = document.getElementById('updateDownloadBtn');
export const updateLaterBtn = document.getElementById('updateLaterBtn');
export const paletteModalEl = document.getElementById('paletteModal');
export const paletteInputEl = document.getElementById('paletteInput');
export const paletteListEl = document.getElementById('paletteList');

// §4.9: 短间隔轮询全部删除; 只在 SSE 断开超 30s 后以 30s 间隔降级轮询, UI 标"离线-轮询中"。
export const FALLBACK_POLL_INTERVAL_MS = 30000;
export const TAB_NAMES = ['agents', 'connectors', 'tasks', 'approvals'];

// 共享可变状态 (拆分前为顶层 let, 跨域模块经此对象读写同一份)。
export const state = {
  hubUrl: '',
  prefs: null,
  agentQuery: '',
  streamStatus: 'connecting',
  hub: null,
  tenantId: null,
  activeTab: 'agents',
  pollTimer: null,
  approvalFilter: 'all',
  eventStream: null,
  streamLive: false,
  fallbackTimer: null,
  fallbackPolling: false,
  fallbackDue: false,
};

export const subscriptionVendor = new Map();
export const subscriptionLookedUp = new Set();
export const subscriptionDetail = { id: null, html: '' };
export const refreshDebounce = {};
// 真实 SSE 状态 (来自 events.js 的 onStatus)。


// 实时推送: 一条 SSE 常驻连接推全租户事件, 各 tab 按事件类型刷新;
// 定时轮询只在 SSE 断开超过阈值未恢复时才启用 (回退)。
export const STREAM_FALLBACK_AFTER_MS = 30000;

export const dataCache = {
  agents: [],
  connectors: [],
  tasks: [],
  approvals: [],
};

export const expandedApproval = { id: null };

export function toArray(res) {
  if (Array.isArray(res)) return res;
  if (res && Array.isArray(res.items)) return res.items;
  return [];
}

export function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function errMsg(e) {
  return e && e.message ? e.message : String(e);
}

export function errStatus(e) {
  if (!e) return null;
  if (typeof e.status === 'number') return e.status;
  if (typeof e.statusCode === 'number') return e.statusCode;
  return null;
}

export function showError(panelName, message) {
  const el = document.querySelector(`[data-error="${panelName}"]`);
  if (!el) return;
  el.textContent = message;
  el.classList.remove('hidden');
}

export function clearError(panelName) {
  const el = document.querySelector(`[data-error="${panelName}"]`);
  if (!el) return;
  el.textContent = '';
  el.classList.add('hidden');
}

export function showSuccess(panelName, message) {
  const el = document.querySelector(`[data-success="${panelName}"]`);
  if (!el) return;
  el.textContent = message;
  el.classList.remove('hidden');
}

export function clearSuccess(panelName) {
  const el = document.querySelector(`[data-success="${panelName}"]`);
  if (!el) return;
  el.textContent = '';
  el.classList.add('hidden');
}

export function statusChipHtml(status) {
  const raw = (status ?? '').toString();
  const lower = raw.toLowerCase();
  let cls = 'chip-default';
  if (lower === 'pending') cls = 'chip-pending';
  else if (lower === 'active' || lower === 'granted') cls = 'chip-active';
  else if (lower === 'suspended' || lower === 'failed' || lower === 'denied') cls = 'chip-danger';
  return `<span class="chip ${cls}">${escapeHtml(raw || '-')}</span>`;
}

export function isConnectorEnabled(conn) {
  if (typeof conn.enabled === 'boolean') return conn.enabled;
  if (typeof conn.is_enabled === 'boolean') return conn.is_enabled;
  const status = (conn.status ?? '').toString().toLowerCase();
  return status === 'enabled' || status === 'active';
}

export function centsToDollarsStr(cents) {
  const num = Number(cents ?? 0) / 100;
  return `$${num.toFixed(2)}`;
}

export function nullableCentsToDollarsStr(cents) {
  if (cents === null || cents === undefined) return '未设置';
  const num = Number(cents) / 100;
  return `$${num.toFixed(2)}`;
}

export function approvalStatusLabel(status) {
  const lower = (status ?? '').toString().toLowerCase();
  if (lower === 'pending') return '待处理';
  if (lower === 'granted') return '已批准';
  if (lower === 'denied') return '已拒绝';
  if (lower === 'needs_info') return '待补充';
  if (lower === 'revoked') return '已撤销';
  if (lower === 'withdrawn') return '已撤回';
  if (lower === 'expired') return '已过期';
  return (status ?? '-').toString();
}
