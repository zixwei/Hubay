// popup 拆分 (move-only): popup-settings.js 域, 由 popup.js 按域逐字拆出。
import { dataCache, errMsg, escapeHtml, settingsBodyEl, settingsViewEl, state, subscriptionDetail, userBtn } from './popup-core.js';
import { savePrefs } from './storage.js';
import { agentIdOf, initialsFor } from './popup-agents.js';
import { updateGroupHtml } from './popup-update.js';

/* ---------------- 设置面板 (§4.6, 与 Windows 同结构同键名) ---------------- */

export const SETTINGS_GROUPS = [
  { title: '语言', items: [
    // 本次只实现中文文案; 选 English / 繁體中文 时界面保持中文。
    { key: 'language', label: '界面语言', type: 'select', options: [['zh-CN', '简体中文'], ['en', 'English'], ['zh-TW', '繁體中文']] },
    { key: 'timeFormat', label: '日期与时间', type: 'select', options: [['24h', '24 小时'], ['12h', '12 小时']] },
    { key: 'timezone', label: '时区显示', type: 'select', options: [['America/New_York', '美东 ET'], ['system', '跟随系统'], ['UTC', 'UTC']] },
  ] },
  { title: '外观', items: [
    { key: 'theme', label: '主题', type: 'select', options: [['system', '跟随系统'], ['dark', '深色'], ['light', '浅色']] },
    { key: 'glass', label: '毛玻璃', type: 'toggle' },
    { label: '强调色', type: 'static', value: '翡翠绿 #22C55E' },
    { key: 'reduceMotion', label: '减少动态', type: 'toggle' },
    { key: 'compactList', label: '紧凑列表', type: 'toggle' },
  ] },
  { title: '权限', items: [
    { key: 'permReadFiles', label: '读取本机文件', type: 'toggle' },
    { key: 'permApproveCommands', label: '执行命令前先批准', type: 'toggle' },
    { key: 'permNetwork', label: '联网访问', type: 'toggle' },
    { key: 'permLocation', label: '位置信息', type: 'toggle' },
    { key: 'permDiagnostics', label: '共享诊断数据', type: 'toggle' },
  ] },
  { title: '通知', items: [
    { key: 'notifyNewApprovals', label: '新的待批准项弹系统通知', type: 'toggle' },
    { key: 'notifyTaskCompleted', label: '任务完成通知', type: 'toggle' },
    { key: 'notifyOnlyWhenIdle', label: '仅在空闲时通知', type: 'toggle' },
  ] },
  { title: '个性化设置', items: [
    { key: 'displayName', label: '显示名称', type: 'text' },
    { key: 'startPage', label: '启动时打开', type: 'select', options: [['agents', 'Agents'], ['tasks', '任务'], ['approvals', '批准']] },
    { key: 'restoreLastSession', label: '恢复上次会话', type: 'toggle' },
    { key: 'desktopNotifications', label: '桌面通知', type: 'toggle' },
    { key: 'sound', label: '提示音', type: 'toggle' },
  ] },
];

export function prefControlHtml(item) {
  if (item.type === 'static') {
    return `<div class="set-row"><span>${item.label}</span><span class="accent-text">${item.value}</span></div>`;
  }
  const v = state.prefs[item.key];
  if (item.type === 'toggle') {
    return `<label class="set-row"><span>${item.label}</span><input type="checkbox" data-pref="${item.key}" ${v ? 'checked' : ''} /></label>`;
  }
  if (item.type === 'select') {
    const opts = item.options.map(([val, text]) => `<option value="${val}" ${v === val ? 'selected' : ''}>${text}</option>`).join('');
    return `<label class="set-row"><span>${item.label}</span><select data-pref="${item.key}">${opts}</select></label>`;
  }
  return `<label class="set-row"><span>${item.label}</span><input type="text" data-pref="${item.key}" value="${escapeHtml(v ?? '')}" /></label>`;
}

export function subscriptionStatusLabel(s) {
  if (s === 'valid') return '有效';
  if (s === 'missing') return '缺失';
  if (s === 'expired') return '已过期';
  if (!s) return '未知';
  return `待核验 (${s})`;
}

export function formatEt(iso) {
  if (!iso) return '未知';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return `${d.toLocaleString('zh-CN', { timeZone: 'America/New_York', hour12: false })} ET`;
}

export function pairingText() {
  if (state.streamStatus === 'connected') return '已配对 · SSE 长连接正常';
  if (state.streamStatus === 'connecting') return '连接中';
  const err = state.eventStream && state.eventStream.lastError;
  return err ? `连接失败: ${err}` : '未配对';
}

export function hubGroupHtml() {
  return `
<section class="set-group glass"><h4>连接 Hub</h4>
<div class="set-row"><span>Hub 地址</span><span class="set-value" title="${escapeHtml(state.hubUrl)}">${escapeHtml(state.hubUrl)}</span></div>
<div class="set-row"><span>租户 ID</span><span class="set-value">${escapeHtml(state.tenantId || '未填写')}</span></div>
<div class="set-row"><span>配对状态</span><span id="pairingText" class="set-value" title="${escapeHtml(pairingText())}">${escapeHtml(pairingText())}</span></div>
<div class="set-actions"><button type="button" class="secondary" data-action="repair">重新配对</button></div>
</section>`;
}

// 订阅组: 租户下各成员订阅状态汇总, 点成员看详情; 不显示用量 (Hub 无用量接口)。
export function subscriptionGroupHtml() {
  const members = dataCache.agents.filter((a) =>
    String(a.status ?? '').toLowerCase() === 'active' && a.subscription_status === 'valid').length;
  const rows = dataCache.agents.map((a) => {
    const id = agentIdOf(a);
    const name = a.name || id;
    const open = subscriptionDetail.id === id;
    return `<button type="button" class="set-row sub-row" data-action="sub-detail" data-id="${escapeHtml(id)}"><span title="${escapeHtml(name)}">${escapeHtml(name)}</span><span>${escapeHtml(subscriptionStatusLabel(a.subscription_status))}</span></button>${open ? `<div class="sub-detail">${subscriptionDetail.html}</div>` : ''}`;
  }).join('');
  return `
<section class="set-group glass"><h4>订阅</h4>
<div class="set-row"><span>成员数 (Active 且订阅有效)</span><span>${members}</span></div>
${rows || '<p class="placeholder">暂无成员</p>'}
</section>`;
}

export async function showSubscriptionDetail(id) {
  if (subscriptionDetail.id === id) {
    subscriptionDetail.id = null;
    renderSettings();
    return;
  }
  subscriptionDetail.id = id;
  subscriptionDetail.html = '加载中...';
  renderSettings();
  let html;
  try {
    const res = await state.hub.getAgentSubscription(id);
    const sub = res && res.subscription;
    const status = escapeHtml(subscriptionStatusLabel(res && res.subscription_status));
    html = sub
      ? `当前套餐: ${escapeHtml(sub.plan_label ?? '未知')}<br>有效期: ${escapeHtml(formatEt(sub.expires_at))}<br>订阅状态: ${status}`
      : `该成员暂无订阅记录<br>订阅状态: ${status}`;
  } catch (e) {
    html = escapeHtml(`加载订阅详情失败: ${errMsg(e)}`);
  }
  if (subscriptionDetail.id === id) {
    subscriptionDetail.html = html;
    renderSettings();
  }
}

export function renderSettings() {
  if (!settingsBodyEl || !state.prefs) return;
  const groups = SETTINGS_GROUPS.map((g) =>
    `<section class="set-group glass"><h4>${g.title}</h4>${g.items.map(prefControlHtml).join('')}</section>`).join('');
  settingsBodyEl.innerHTML = groups + hubGroupHtml() + subscriptionGroupHtml() + updateGroupHtml();
}

export function openSettings() {
  renderSettings();
  settingsViewEl.classList.remove('hidden');
}

export function closeSettings() {
  settingsViewEl.classList.add('hidden');
}

export function applyAppearance() {
  if (!state.prefs) return;
  const body = document.body;
  body.classList.toggle('no-glass', state.prefs.glass === false);
  body.classList.toggle('reduce-motion', !!state.prefs.reduceMotion);
  body.classList.toggle('compact', !!state.prefs.compactList);
  const light = state.prefs.theme === 'light'
    || (state.prefs.theme === 'system' && window.matchMedia('(prefers-color-scheme: light)').matches);
  body.classList.toggle('theme-light', light);
  if (userBtn) {
    const n = state.prefs.displayName || '';
    userBtn.textContent = n ? initialsFor(n) : '?';
    userBtn.title = n || '个性化设置';
  }
}

export async function handlePrefChange(e) {
  const el = e.target.closest('[data-pref]');
  if (!el) return;
  const key = el.dataset.pref;
  const value = el.type === 'checkbox' ? el.checked : el.value;
  state.prefs = await savePrefs({ [key]: value });
  applyAppearance();
}
