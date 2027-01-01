// popup 拆分 (move-only): popup-tasks.js 域, 由 popup.js 按域逐字拆出。
import { clearError, dataCache, errMsg, escapeHtml, showError, state, statusChipHtml, taskAgentSelect, taskForm, taskModal, tasksListEl, toArray } from './popup-core.js';
import { mainSlotId } from './popup-agents.js';

/* ---------------- Tasks ---------------- */

export function renderTasks() {
  if (!tasksListEl) return;
  if (!dataCache.tasks.length) {
    tasksListEl.innerHTML = '<p class="placeholder">暂无任务</p>';
    return;
  }
  tasksListEl.innerHTML = dataCache.tasks.map((task) => {
    const id = task.task_id ?? task.id ?? '';
    const title = task.title ?? '未命名任务';
    const agentLabel = task.agent_name ?? task.agent_id ?? '-';
    const status = (task.status ?? '').toString();
    const attemptCount = task.attempt_count ?? 0;
    const failureReason = task.failure_reason;
    return `
<div class="card task-card clickable" data-action="open-task" data-id="${escapeHtml(id)}">
<div class="card-row">
<div class="card-main">
<div class="card-title">${escapeHtml(title)}</div>
<div class="card-sub">Agent: ${escapeHtml(agentLabel)}</div>
<div class="card-sub">尝试次数: ${escapeHtml(attemptCount)}</div>
${failureReason ? `<div class="card-sub card-danger-text">失败原因: ${escapeHtml(failureReason)}</div>` : ''}
</div>
<div class="card-side">${statusChipHtml(status)}</div>
</div>
</div>
`;
  }).join('');
}

export function openTaskDetail(id) {
  chrome.tabs.create({ url: chrome.runtime.getURL('task-detail.html?id=' + encodeURIComponent(id)) });
}

export async function refreshTasks() {
  try {
    const res = await state.hub.listTasks();
    dataCache.tasks = toArray(res);
    clearError('tasks');
    renderTasks();
  } catch (e) {
    showError('tasks', `加载任务列表失败: ${errMsg(e)}`);
  }
}

export function populateTaskAgentOptions() {
  const options = dataCache.agents
    .filter((agent) => (agent.status ?? '').toString().toLowerCase() === 'active')
    .map((agent) => {
    const id = agent.agent_id ?? agent.id ?? '';
    const name = agent.name ?? id;
    return `<option value="${escapeHtml(id)}">${escapeHtml(name)}</option>`;
  }).join('');
  taskAgentSelect.innerHTML = options || '<option value="">暂无可用 Agent</option>';
  // 指派给默认当前主聊成员 (§4.11), 主聊不是 Active 时退回第一项。
  const slot = mainSlotId();
  if (Array.from(taskAgentSelect.options).some((o) => o.value === slot)) taskAgentSelect.value = slot;
}

export function openTaskModal() {
  taskForm.reset();
  clearError('taskForm');
  populateTaskAgentOptions();
  taskModal.classList.remove('hidden');
}

export function closeTaskModal() {
  taskModal.classList.add('hidden');
}

export async function handleTaskSubmit(e) {
  e.preventDefault();
  const formData = new FormData(taskForm);
  const agentId = (formData.get('agent_id') ?? '').toString().trim();
  const title = (formData.get('title') ?? '').toString().trim();
  const taskClass = (formData.get('task_class') ?? 'REQUIRED').toString().trim() || 'REQUIRED';
  const body = (formData.get('body') ?? '').toString();
  if (!agentId || !title) {
    showError('taskForm', '请选择 Agent 并填写标题');
    return;
  }
  const submitBtn = taskForm.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = true;
  // #k0v13z (白皮书 v1.1 §7.3): 一次调用异步派发。任务与正文在 Hub 同一
  // 事务落库; 每次提交一个派发键, 重试复用同一个, 不会建出重复任务。
  // 成功即关弹窗、打开详情页 (详情页订阅 tasks=<id>), 不等终态、不手动
  // 刷新列表 (新行由 task.created 事件推来)。
  const request = {
    agent_id: agentId,
    title,
    task_class: taskClass,
    client_idempotency_key: crypto.randomUUID(),
  };
  if (body) request.body = body;
  let newTaskId = null;
  let lastErr = null;
  try {
    clearError('taskForm');
    for (let attempt = 0; attempt < 2 && !newTaskId; attempt++) {
      try {
        const created = await state.hub.createTask(request);
        newTaskId = created?.task_id ?? created?.id ?? created?.data?.task_id ?? created?.data?.id;
        if (!newTaskId) throw new Error('未获取到新任务 ID');
      } catch (e2) {
        lastErr = e2;
        // 超时/断网 (status 0): 结果未知, 用同一键单次重试确认; 其他错误
        // (403 门禁/预算、400) 表示 Hub 未建任何东西, 不重试。
        if (!(e2 && e2.status === 0)) break;
      }
    }
    if (!newTaskId) {
      if (lastErr && lastErr.status === 0) {
        showError('taskForm', '派发结果未知 (同一派发键可安全重试), 请稍后在任务列表确认');
      } else {
        showError('taskForm', `派发任务失败: ${errMsg(lastErr)}`);
      }
      return;
    }
    closeTaskModal();
    openTaskDetail(newTaskId);
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
}
