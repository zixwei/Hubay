// popup 拆分 (move-only): popup-approvals.js 域, 由 popup.js 按域逐字拆出。
import { approvalsListEl, clearError, dataCache, errMsg, escapeHtml, expandedApproval, showError, state, statusChipHtml, toArray } from './popup-core.js';
import { isPendingApproval, refreshAgents } from './popup-agents.js';

/* ---------------- Approvals ---------------- */

export function updateApprovalsTabLabel() {
  const pendingCount = dataCache.approvals.filter(isPendingApproval).length;
  const btn = document.querySelector('.tab-btn[data-tab="approvals"]');
  if (btn) {
    btn.innerHTML = pendingCount > 0 ? `批准<span class="tab-badge">${pendingCount}</span>` : '批准';
  }
  const titleEl = document.getElementById('approvalsTitle');
  if (titleEl) {
    titleEl.textContent = pendingCount > 0 ? `待批准、${pendingCount} 项 · 需你处理` : '全部处理完了';
  }
}

// 大白话后果说明: 只覆盖已知操作, 其余按"操作 + 目标"如实描述, 不编后果。
export function approvalConsequence(item) {
  const op = item.operation ?? '-';
  const target = item.target ?? '-';
  return `批准后, 将允许对「${target}」执行「${op}」。`;
}

export function renderApprovalDetail(item) {
  const decidedBy = item.decided_by ?? '-';
  let usedText = '-';
  if (item.used === true) usedText = '已使用';
  else if (item.used === false) usedText = '未使用';
  return `
<div class="card-detail">
<div class="detail-row"><span class="detail-label">决定人</span><span class="detail-value">${escapeHtml(decidedBy)}</span></div>
<div class="detail-row"><span class="detail-label">使用状态</span><span class="detail-value">${escapeHtml(usedText)}</span></div>
</div>
`;
}

export function filteredApprovals() {
  if (state.approvalFilter === 'all') return dataCache.approvals;
  return dataCache.approvals.filter((a) => (a.status ?? '').toString().toLowerCase() === state.approvalFilter);
}

export function renderApprovals() {
  if (!approvalsListEl) return;
  const items = filteredApprovals();
  if (!items.length) {
    approvalsListEl.innerHTML = '<p class="placeholder">暂无批准记录</p>';
    return;
  }
  approvalsListEl.innerHTML = items.map((item) => {
    const id = item.approval_id ?? item.id ?? '';
    const status = (item.status ?? '').toString();
    const lower = status.toLowerCase();
    const expanded = expandedApproval.id === id;
    let actionHtml = '';
    if (lower === 'pending') {
      actionHtml = `<button class="primary" data-action="approve-approval" data-id="${escapeHtml(id)}">批准</button><button class="secondary" data-action="deny-approval" data-id="${escapeHtml(id)}">拒绝</button><button class="secondary" data-action="withdraw-approval" data-id="${escapeHtml(id)}">撤回</button>`;
    } else if (lower === 'granted' && !item.used) {
      actionHtml = `<button class="secondary" data-action="revoke-approval" data-id="${escapeHtml(id)}">撤销批准</button>`;
    }
    return `
<div class="card approval-card">
<div class="card-row clickable" data-action="toggle-approval" data-id="${escapeHtml(id)}">
<div class="card-main">
<div class="card-title">${escapeHtml(item.operation ?? '-')}</div>
<div class="card-sub">目标: ${escapeHtml(item.target ?? '-')}</div>
<div class="card-sub">申请人: ${escapeHtml(item.requested_by ?? '-')}</div>
<div class="card-sub">原因: ${escapeHtml(item.reason ?? '-')}</div>
<div class="card-sub">时间: ${escapeHtml(item.created_at ?? item.requested_at ?? '-')}</div>
<div class="card-sub consequence">${escapeHtml(approvalConsequence(item))}</div>
</div>
<div class="card-side">${statusChipHtml(status)}</div>
</div>
${actionHtml ? `<div class="card-actions">${actionHtml}</div>` : ''}
${expanded ? renderApprovalDetail(item) : ''}
</div>
`;
  }).join('');
}

export async function toggleApprovalExpand(id) {
  expandedApproval.id = expandedApproval.id === id ? null : id;
  renderApprovals();
  if (expandedApproval.id !== id) return;
  // 展开时拉单条最新详情 (getApproval), 不只靠列表缓存。
  try {
    const fresh = await state.hub.getApproval(id);
    const idx = dataCache.approvals.findIndex(
      (a) => (a.approval_id ?? a.id) === id);
    if (idx >= 0 && fresh) dataCache.approvals[idx] = { ...dataCache.approvals[idx], ...fresh };
    renderApprovals();
  } catch (e) {
    showError('approvals', `加载审批详情失败: ${errMsg(e)}`);
  }
}

export async function handleNewApproval() {
  const operation = prompt('操作名 (如 budget.limit.set):', '');
  if (!operation) return;
  const target = prompt('目标:', '') ?? '';
  const reason = prompt('原因:', '') ?? '';
  try {
    clearError('approvals');
    await state.hub.createApproval({ operation, target, reason });
    await refreshApprovals();
  } catch (e) {
    showError('approvals', `新建审批失败: ${errMsg(e)}`);
  }
}

export async function handleNewAgent() {
  const agentId = prompt('成员 id:', '');
  if (!agentId) return;
  const name = prompt('成员名字:', agentId) ?? agentId;
  try {
    clearError('agents');
    await state.hub.createAgent({ agent_id: agentId, name, endpoint: '' });
    await refreshAgents();
  } catch (e) {
    showError('agents', `新建成员失败: ${errMsg(e)}`);
  }
}

export async function handleMemberMenuAction(action, id) {
  if (!id) return;
  try {
    clearError('agents');
    if (action === 'view-agent') {
      const agent = await state.hub.getAgent(id);
      alert(`${agent.name || id}\n状态: ${agent.status ?? '-'}\nID: ${id}`);
    } else if (action === 'approve-agent') {
      await state.hub.approveAgent(id);
      await refreshAgents();
    } else if (action === 'suspend-agent') {
      if (!confirm(`暂停成员 ${id}? 暂停后它的钥匙失效。`)) return;
      await state.hub.suspendAgent(id);
      await refreshAgents();
    }
  } catch (e) {
    showError('agents', `成员操作失败: ${errMsg(e)}`);
  }
}

export async function handleApprovalDecision(id, action, btn) {
  const reason = prompt('请输入原因 (可留空):', '');
  if (reason === null) return;
  if (btn) btn.disabled = true;
  try {
    clearError('approvals');
    if (action === 'approve') {
      await state.hub.approveApproval(id, reason);
    } else {
      await state.hub.denyApproval(id, reason);
    }
    // SSE 在线时靠 approval.* 事件刷新; 断线时补一次单发刷新 (非轮询)。
    if (!state.streamLive) await refreshApprovals();
  } catch (e) {
    showError('approvals', `操作审批失败: ${errMsg(e)}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

export async function refreshApprovals() {
  try {
    const res = await state.hub.listApprovals();
    dataCache.approvals = toArray(res);
    clearError('approvals');
    renderApprovals();
    updateApprovalsTabLabel();
  } catch (e) {
    showError('approvals', `加载批准列表失败: ${errMsg(e)}`);
  }
}
