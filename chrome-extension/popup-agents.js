// popup 拆分 (move-only): popup-agents.js 域, 由 popup.js 按域逐字拆出。
import { agentSummaryEl, agentsListEl, clearError, ctxMenuEl, dataCache, errMsg, escapeHtml, mainSlotEl, showError, state, subscriptionLookedUp, subscriptionVendor, toArray } from './popup-core.js';
import { savePrefs } from './storage.js';
import { updateApprovalsTabLabel } from './popup-approvals.js';
import { conv, refreshConversation } from './popup-conv.js';

/* ---------------- Agents: 大圆主聊 + 联系人列表 (§4.2 / §4.3) ---------------- */

// vendor 值 -> 本地官方 logo (§4.14); 大圆 / 列表 / 会话头全走这张表。
export const VENDOR_LOGOS = {
  muse: 'icons/vendor/logo-muse.png',
  claude: 'icons/vendor/logo-claude.png',
  gemini: 'icons/vendor/logo-gemini.png',
  chatgpt: 'icons/vendor/logo-chatgpt.png',
  grok: 'icons/vendor/logo-grok.png',
  cue: 'icons/vendor/logo-cue.png',
};
export const DEFAULT_MAIN_SLOT = 'muse';
export const DEFAULT_MAIN_SLOT_ROLE = '总协调 · 主脑';
export const AGENT_LOAD_LIMIT = 5;
export const STATE_LABELS = { running: '运行中', idle: '空闲', waiting: '等批准', offline: '离线' };
export const ICON_BACK = '<svg viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg>';

export function agentIdOf(agent) {
  return (agent && (agent.agent_id ?? agent.id)) || '';
}

export function taskIdOf(task) {
  return (task && (task.task_id ?? task.id)) || '';
}

export function isPendingApproval(a) {
  return String((a && a.status) ?? '').toLowerCase() === 'pending';
}

export function mainSlotId() {
  return (state.prefs && state.prefs.mainSlotAgentId) || DEFAULT_MAIN_SLOT;
}

// 本地厂商映射优先, 没有时用订阅记录的 vendor 补位 (Hub 的 agent 记录无 vendor 字段)。
export function vendorFor(id) {
  const local = state.prefs && state.prefs.vendorMap ? state.prefs.vendorMap[id] : null;
  const v = local || subscriptionVendor.get(id);
  return v ? String(v).toLowerCase() : null;
}

// Hub 无 role 字段; 插件没有注册入口, 取不到角色时显示"角色未知"。
export function roleFor(id) {
  if (id === DEFAULT_MAIN_SLOT) return DEFAULT_MAIN_SLOT_ROLE;
  return '角色未知';
}

export function workingTasksOf(id) {
  return dataCache.tasks.filter((t) => t.agent_id === id && String(t.status ?? '').toLowerCase() === 'working');
}

// 四种状态派生 (§4.3), 只用 GET /agents、/tasks、/approvals。
export function deriveAgentState(agent) {
  const id = agentIdOf(agent);
  const status = String(agent.status ?? '').toLowerCase();
  if (status === 'suspended') return 'offline';
  const waiting = dataCache.approvals.some((a) => isPendingApproval(a) && a.target === id);
  if (status === 'pending' || waiting) return 'waiting';
  if (status !== 'active') return 'offline';
  return workingTasksOf(id).length ? 'running' : 'idle';
}

export function agentStatusLine(agent, state) {
  const id = agentIdOf(agent);
  if (state === 'running') {
    const t = workingTasksOf(id)[0];
    return `正在做: ${t.title || taskIdOf(t)}`;
  }
  if (state === 'waiting') {
    const a = dataCache.approvals.find((x) => isPendingApproval(x) && x.target === id);
    return a ? `等批准: ${a.operation ?? '-'}` : '等批准: 成员准入';
  }
  if (state === 'offline') {
    return String(agent.status ?? '').toLowerCase() === 'suspended' ? '已暂停' : '离线';
  }
  return '空闲';
}

export function stateBadgeHtml(state) {
  return `<span class="state-badge state-${state}"><span class="dot"></span>${STATE_LABELS[state]}</span>`;
}

export function initialsFor(name) {
  const t = String(name ?? '').trim();
  if (!t) return '?';
  const latin = t.replace(/[^A-Za-z0-9]/g, '');
  return latin ? latin.slice(0, 2).toUpperCase() : Array.from(t)[0];
}

// 头像单一渲染路径: 字母圆垫底, logo 盖在上面; 失败先重试一次, 再失败才隐藏 logo 露字母, 不删图。
export function avatarHtml(vendor, name, size) {
  const src = vendor ? VENDOR_LOGOS[vendor] : null;
  const img = src
    ? `<img class="avatar-img" src="${escapeHtml(src)}" data-src="${escapeHtml(src)}" data-retry="0" alt="" />`
    : '';
  return `<span class="avatar avatar-${size}"><span class="avatar-letters">${escapeHtml(initialsFor(name))}</span>${img}</span>`;
}

export function handleAvatarError(e) {
  const img = e.target;
  if (!(img instanceof HTMLImageElement) || !img.classList.contains('avatar-img')) return;
  if (img.dataset.retry === '0') {
    img.dataset.retry = '1';
    setTimeout(() => { img.src = `${img.dataset.src}?retry=1`; }, 300);
  } else {
    img.classList.add('avatar-failed');
  }
}

export function renderMainSlot() {
  if (!mainSlotEl) return;
  const id = mainSlotId();
  const agent = dataCache.agents.find((a) => agentIdOf(a) === id) || null;
  const name = agent ? (agent.name || id) : id;
  mainSlotEl.disabled = !agent;
  mainSlotEl.dataset.id = id;
  mainSlotEl.title = agent ? `打开与 ${name} 的会话` : `主聊成员 ${id} 尚未在 Hub 注册`;
  mainSlotEl.innerHTML = `
${avatarHtml(vendorFor(id), name, 'xl')}
<span class="main-slot-name" title="${escapeHtml(name)}">${escapeHtml(name)}</span>
<span class="main-slot-role">${escapeHtml(agent ? roleFor(id) : '未注册')}</span>
${agent ? stateBadgeHtml(deriveAgentState(agent)) : ''}
`;
}

export function renderAgentSummary() {
  if (!agentSummaryEl) return;
  const counts = { running: 0, idle: 0, waiting: 0, offline: 0 };
  dataCache.agents.forEach((a) => { counts[deriveAgentState(a)] += 1; });
  const text = `${counts.running} 运行中 · ${counts.idle} 空闲 · ${counts.waiting} 等批准 · ${counts.offline} 离线`;
  agentSummaryEl.textContent = text;
  agentSummaryEl.title = text;
}

export function memberRowHtml(agent) {
  const id = agentIdOf(agent);
  const name = agent.name || id;
  const state = deriveAgentState(agent);
  const role = roleFor(id);
  const line = agentStatusLine(agent, state);
  const load = workingTasksOf(id).length;
  const pct = Math.min(100, Math.round((load / AGENT_LOAD_LIMIT) * 100));
  return `
<div class="member-row" data-action="open-conv" data-id="${escapeHtml(id)}" tabindex="0">
${avatarHtml(vendorFor(id), name, 'md')}
<div class="member-main">
<div class="member-top"><span class="member-name" title="${escapeHtml(name)}">${escapeHtml(name)}</span>${stateBadgeHtml(state)}</div>
<div class="member-sub" title="${escapeHtml(role)}">${escapeHtml(role)}</div>
<div class="member-sub" title="${escapeHtml(line)}">${escapeHtml(line)}</div>
<div class="load-bar" title="当前负载 ${load} / ${AGENT_LOAD_LIMIT}"><span style="width:${pct}%"></span></div>
</div>
</div>
`;
}

export function renderAgents() {
  if (!agentsListEl) return;
  renderMainSlot();
  renderAgentSummary();
  const slot = mainSlotId();
  const q = state.agentQuery.trim().toLowerCase();
  const list = dataCache.agents
    .filter((a) => agentIdOf(a) !== slot)
    .filter((a) => {
      if (!q) return true;
      const id = agentIdOf(a);
      return [a.name, id, roleFor(id)].some((s) => String(s ?? '').toLowerCase().includes(q));
    });
  if (!list.length) {
    agentsListEl.innerHTML = `<p class="placeholder">${q ? '没有匹配的成员' : '暂无其他成员'}</p>`;
    return;
  }
  agentsListEl.innerHTML = list.map(memberRowHtml).join('');
}

// 订阅记录补位 vendor: 无记录时 200 + subscription null, 不当 404。
export async function fillSubscriptionVendors() {
  for (const agent of dataCache.agents) {
    const id = agentIdOf(agent);
    if (!id || (state.prefs && state.prefs.vendorMap && state.prefs.vendorMap[id]) || subscriptionLookedUp.has(id)) continue;
    subscriptionLookedUp.add(id);
    try {
      const res = await state.hub.getAgentSubscription(id);
      const vendor = res && res.subscription ? res.subscription.vendor : null;
      if (vendor) {
        subscriptionVendor.set(id, vendor);
        renderAgents();
      }
    } catch (e) {
      // 取不到订阅就保持字母圆。
    }
  }
}

// 成员列表的四种状态依赖任务与审批: 三个接口一起取。
export async function refreshAgents() {
  try {
    const [agents, tasks, approvals] = await Promise.all([
      state.hub.listAgents(),
      state.hub.listTasks(),
      state.hub.listApprovals(),
    ]);
    dataCache.agents = toArray(agents);
    dataCache.tasks = toArray(tasks);
    dataCache.approvals = toArray(approvals);
    clearError('agents');
    renderAgents();
    updateApprovalsTabLabel();
    fillSubscriptionVendors();
    if (conv.agentId) refreshConversation();
  } catch (e) {
    showError('agents', `加载成员列表失败: ${errMsg(e)}`);
  }
}

export async function setMainSlot(id) {
  if (!id) return;
  state.prefs = await savePrefs({ mainSlotAgentId: id });
  renderAgents();
}

export function showMemberMenu(id, x, y) {
  ctxMenuEl.dataset.id = id;
  ctxMenuEl.classList.remove('hidden');
  const rect = ctxMenuEl.getBoundingClientRect();
  ctxMenuEl.style.left = `${Math.max(4, Math.min(x, window.innerWidth - rect.width - 4))}px`;
  ctxMenuEl.style.top = `${Math.max(4, Math.min(y, window.innerHeight - rect.height - 4))}px`;
}

export function hideMemberMenu() {
  ctxMenuEl.classList.add('hidden');
}
