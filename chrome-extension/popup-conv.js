// popup 拆分 (move-only): popup-conv.js 域, 由 popup.js 按域逐字拆出。
import { clearError, convDispatchCountEl, convDispatchEl, convDispatchListEl, convHeaderEl, convInputEl, convMessagesEl, convSendBtn, convStopBtn, convTaskEl, convViewEl, dataCache, errMsg, escapeHtml, showError, state, toArray } from './popup-core.js';
import { savePrefs } from './storage.js';
import { ICON_BACK, agentIdOf, avatarHtml, deriveAgentState, roleFor, stateBadgeHtml, taskIdOf, vendorFor } from './popup-agents.js';

/* ---------------- 会话 (§4.4, 420px 排布) ---------------- */

export const conv = { agentId: null, taskId: null, sending: false, uploading: false };

export function currentTaskFor(id) {
  const list = dataCache.tasks.filter((t) => t.agent_id === id
    && ['working', 'submitted'].includes(String(t.status ?? '').toLowerCase()));
  list.sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0));
  return list[0] || null;
}

export function taskStatusLabel(status) {
  const s = String(status ?? '').toLowerCase();
  if (s === 'submitted') return '待处理';
  if (s === 'working') return '进行中';
  if (s === 'completed') return '已完成';
  if (s === 'failed') return '失败';
  if (s === 'cancelled') return '已取消';
  return s || '未知';
}

// 正文取 payload.text; 推理过程 / 结果等其余字段按 Hub 返回原样列出, 不猜键名;
// 步骤数 / 时长 Hub 未定义, 显示"未知"。
export function convMessageHtml(msg) {
  const fromUser = msg.sender_agent_id === 'console';
  const payload = msg.payload;
  const isObj = payload && typeof payload === 'object';
  const text = isObj ? payload.text : payload;
  const extras = isObj ? Object.entries(payload).filter(([k]) => k !== 'text') : [];
  const extrasHtml = extras.map(([k, v]) =>
    `<div class="bubble-extra">${escapeHtml(k)}: ${escapeHtml(typeof v === 'string' ? v : JSON.stringify(v))}</div>`).join('');
  const meta = `${fromUser ? '我' : (msg.sender_agent_id ?? '-')} · ${msg.event_type ?? '-'}`;
  return `
<div class="bubble ${fromUser ? 'bubble-user' : 'bubble-agent'}">
<div class="bubble-meta" title="${escapeHtml(`${meta} · ${msg.created_at ?? ''}`)}">${escapeHtml(meta)}</div>
${text !== undefined && text !== null && text !== '' ? `<div class="bubble-text">${escapeHtml(text)}</div>` : ''}
${extrasHtml}
${!fromUser && !extras.length ? '<div class="bubble-extra">步骤数 · 时长: 未知</div>' : ''}
</div>
`;
}

// 派发记录: 该 agent 派出去的任务 (GET /tasks 按 created_by_agent_id); 420px 下默认折叠。
export function renderDispatchRecords(id) {
  const list = dataCache.tasks.filter((t) => t.created_by_agent_id === id);
  list.sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0));
  convDispatchEl.classList.toggle('hidden', !list.length);
  convDispatchCountEl.textContent = `派发记录 (${list.length})`;
  convDispatchListEl.innerHTML = list.map((t) => {
    const line = `派发 ${t.agent_id ?? '-'} · ${t.title ?? ''} #${taskIdOf(t)} · ${taskStatusLabel(t.status)}`;
    return `<div class="dispatch-line" title="${escapeHtml(line)}">${escapeHtml(line)}</div>`;
  }).join('');
}

export async function openConversation(id) {
  if (!id) return;
  conv.agentId = id;
  convViewEl.classList.remove('hidden');
  if (state.prefs && state.prefs.restoreLastSession) {
    state.prefs = await savePrefs({ lastConvAgentId: id });
  }
  await refreshConversation();
}

export function closeConversation() {
  conv.agentId = null;
  conv.taskId = null;
  convViewEl.classList.add('hidden');
}

export async function refreshConversation() {
  const id = conv.agentId;
  if (!id) return;
  const agent = dataCache.agents.find((a) => agentIdOf(a) === id);
  const name = agent ? (agent.name || id) : id;
  convHeaderEl.innerHTML = `
<button type="button" class="icon-btn" data-action="close-conv" title="返回">${ICON_BACK}</button>
${avatarHtml(vendorFor(id), name, 'md')}
<div class="conv-head-main">
<div class="member-name" title="${escapeHtml(name)}">${escapeHtml(name)}</div>
<div class="member-sub">${escapeHtml(roleFor(id))}</div>
</div>
${agent ? stateBadgeHtml(deriveAgentState(agent)) : ''}
`;
  const task = currentTaskFor(id);
  conv.taskId = task ? taskIdOf(task) : null;
  convTaskEl.textContent = task ? `当前任务: ${task.title || conv.taskId} · ${taskStatusLabel(task.status)}` : '';
  convTaskEl.title = task ? `${task.title ?? ''} #${conv.taskId}` : '';
  convInputEl.placeholder = `给 ${name} 发消息`;
  convStopBtn.disabled = !task;
  renderDispatchRecords(id);
  if (!task) {
    convMessagesEl.innerHTML = '<p class="placeholder">暂无进行中任务</p>';
    return;
  }
  try {
    const list = toArray(await state.hub.listTaskMessages(conv.taskId));
    if (conv.agentId !== id) return;
    list.sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
    convMessagesEl.innerHTML = list.length ? list.map(convMessageHtml).join('') : '<p class="placeholder">暂无消息</p>';
    convMessagesEl.scrollTop = convMessagesEl.scrollHeight;
    clearError('conv');
  } catch (e) {
    showError('conv', `加载消息失败: ${errMsg(e)}`);
  }
}

// 没有当前任务: #k0v13z 一次调用派发 (body + 派发键, 超时/断网同键单次重试确认)。
// title 默认取 text 前 20 字符; 发文件时传入文件名作 title。返回 task 供上传使用。
export async function dispatchFromConversation(text, titleSource) {
  const request = {
    agent_id: conv.agentId,
    title: Array.from(titleSource ?? text).slice(0, 20).join(''),
    task_class: 'REQUIRED',
    body: text,
    client_idempotency_key: crypto.randomUUID(),
  };
  let lastErr = null;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const task = await state.hub.createTask(request);
      return { ok: true, task };
    } catch (e) {
      lastErr = e;
      if (!(e && e.status === 0)) break;
    }
  }
  if (lastErr && lastErr.status === 0) {
    return { ok: false, message: '派发结果未知 (同一派发键可安全重试), 请稍后在任务列表确认' };
  }
  return { ok: false, message: `派发失败: ${errMsg(lastErr)}` };
}

// 新任务 / 新消息由 SSE 推来, 发完不手动刷新。
export async function handleConvSend() {
  const text = convInputEl.value.trim();
  if (!text || conv.sending || conv.uploading || !conv.agentId) return;
  conv.sending = true;
  convSendBtn.disabled = true;
  clearError('conv');
  try {
    if (!conv.taskId) {
      const result = await dispatchFromConversation(text);
      if (!result.ok) {
        showError('conv', result.message);
        return;
      }
    } else {
      await state.hub.sendTaskMessage(conv.taskId, {
        sender_agent_id: 'console',
        recipient_agent_id: conv.agentId,
        event_type: 'task.body',
        payload: { text },
      });
    }
    convInputEl.value = '';
  } catch (e) {
    showError('conv', `发送失败: ${errMsg(e)}`);
  } finally {
    conv.sending = false;
    convSendBtn.disabled = conv.uploading;
  }
}
