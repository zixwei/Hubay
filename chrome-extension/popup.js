// popup 拆分 (move-only): popup.js 域, 由 popup.js 按域逐字拆出。
import { TAB_NAMES, agentSearchEl, agentsListEl, approvalFilterChipsEl, approvalsListEl, convFileBtn, convFileInput, convHeaderEl, convInputEl, convSendBtn, convStopBtn, ctxMenuEl, errMsg, hubAddressEl, mainEl, mainSlotEl, newTaskBtn, openSettingsBtn, paletteBtn, paletteInputEl, paletteListEl, paletteModalEl, refreshBtn, settingsBodyEl, settingsBtn, settingsDoneBtn, settingsResetBtn, showError, state, tabButtons, taskForm, taskModal, tasksListEl, unconfiguredEl, updateDownloadBtn, updateLaterBtn, userBtn } from './popup-core.js';
import { HubClient } from './api.js';
import { getPrefs, getSettings, resetPrefs } from './storage.js';
import { handleAvatarError, hideMemberMenu, refreshAgents, renderAgents, setMainSlot, showMemberMenu } from './popup-agents.js';
import { handleApprovalDecision, handleMemberMenuAction, handleNewAgent, handleNewApproval, refreshApprovals, renderApprovals, toggleApprovalExpand } from './popup-approvals.js';
import { closeConversation, conv, handleConvSend, openConversation } from './popup-conv.js';
import { closePalette, openPalette, refreshActive, renderPalette, runPalette, visiblePaletteIndexes } from './popup-palette.js';
import { activateTab, renderSseButton, startEventStream, stopEventStream, stopPolling } from './popup-realtime.js';
import { applyAppearance, closeSettings, handlePrefChange, openSettings, renderSettings, showSubscriptionDetail } from './popup-settings.js';
import { closeTaskModal, handleTaskSubmit, openTaskDetail, openTaskModal } from './popup-tasks.js';
import { UPDATE_SNOOZE_KEY, checkForUpdate, closeUpdateModal, downloadUpdate, openUpdateModal, updateState } from './popup-update.js';
import { handleConvFileChosen, handleConvFileClick, handleConvStop } from './popup-upload.js';

/* ---------------- Events ---------------- */

openSettingsBtn.addEventListener('click', () => {
  chrome.runtime.openOptionsPage();
});


tabButtons.forEach((btn) => {
  btn.addEventListener('click', () => activateTab(btn.dataset.tab));
});

function bindEvents() {
  // 头像加载失败走同一条路径 (error 不冒泡, 用捕获阶段)。
  document.addEventListener('error', handleAvatarError, true);

  agentsListEl.addEventListener('click', (e) => {
    const actionEl = e.target.closest('[data-action]');
    if (!actionEl) return;
    if (actionEl.dataset.action === 'open-conv') openConversation(actionEl.dataset.id);
  });
  agentsListEl.addEventListener('keydown', (e) => {
    const row = e.target.closest('[data-action="open-conv"]');
    if (row && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault();
      openConversation(row.dataset.id);
    }
  });
  agentsListEl.addEventListener('contextmenu', (e) => {
    const row = e.target.closest('[data-action="open-conv"]');
    if (!row) return;
    e.preventDefault();
    showMemberMenu(row.dataset.id, e.clientX, e.clientY);
  });
  ctxMenuEl.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-action]');
    if (btn) {
      const action = btn.dataset.action;
      if (action === 'set-main') setMainSlot(ctxMenuEl.dataset.id);
      else handleMemberMenuAction(action, ctxMenuEl.dataset.id);
    }
    hideMemberMenu();
  });
  const newAgentBtn = document.getElementById('newAgentBtn');
  if (newAgentBtn) newAgentBtn.addEventListener('click', handleNewAgent);
  const newApprovalBtn = document.getElementById('newApprovalBtn');
  if (newApprovalBtn) newApprovalBtn.addEventListener('click', handleNewApproval);
  document.addEventListener('click', (e) => {
    if (!ctxMenuEl.contains(e.target)) hideMemberMenu();
  });
  mainSlotEl.addEventListener('click', () => openConversation(mainSlotEl.dataset.id));
  agentSearchEl.addEventListener('input', () => {
    state.agentQuery = agentSearchEl.value;
    renderAgents();
  });

  convHeaderEl.addEventListener('click', (e) => {
    if (e.target.closest('[data-action="close-conv"]')) closeConversation();
  });
  convSendBtn.addEventListener('click', handleConvSend);
  convStopBtn.addEventListener('click', handleConvStop);
  convFileBtn.addEventListener('click', handleConvFileClick);
  convFileInput.addEventListener('change', handleConvFileChosen);
  convInputEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleConvSend();
    }
  });

  refreshBtn.addEventListener('click', refreshActive);
  settingsBtn.addEventListener('click', openSettings);
  userBtn.addEventListener('click', openSettings);
  paletteBtn.addEventListener('click', openPalette);
  paletteInputEl.addEventListener('input', renderPalette);
  paletteInputEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      const idx = visiblePaletteIndexes();
      if (idx.length) runPalette(idx[0]);
    } else if (e.key === 'Escape') {
      closePalette();
    }
  });
  paletteListEl.addEventListener('click', (e) => {
    const item = e.target.closest('[data-index]');
    if (item) runPalette(Number(item.dataset.index));
  });
  paletteModalEl.addEventListener('click', (e) => {
    if (e.target === paletteModalEl) closePalette();
  });

  settingsBodyEl.addEventListener('change', handlePrefChange);
  settingsBodyEl.addEventListener('click', (e) => {
    const actionEl = e.target.closest('[data-action]');
    if (!actionEl) return;
    const action = actionEl.dataset.action;
    if (action === 'repair') chrome.runtime.openOptionsPage();
    else if (action === 'sub-detail') showSubscriptionDetail(actionEl.dataset.id);
    else if (action === 'check-update') checkForUpdate();
    else if (action === 'open-update') openUpdateModal();
  });
  settingsDoneBtn.addEventListener('click', closeSettings);
  settingsResetBtn.addEventListener('click', async () => {
    // 恢复默认: 保留本地厂商映射与主聊槽位以外的全部恢复 (vendorMap 由 resetPrefs 保留)。
    state.prefs = await resetPrefs();
    applyAppearance();
    renderSettings();
    renderAgents();
  });

  updateDownloadBtn.addEventListener('click', downloadUpdate);
  updateLaterBtn.addEventListener('click', () => {
    if (updateState.info) {
      chrome.storage.local.set({ [UPDATE_SNOOZE_KEY]: updateState.info.version });
    }
    closeUpdateModal();
  });


  tasksListEl.addEventListener('click', (e) => {
    const actionEl = e.target.closest('[data-action="open-task"]');
    if (!actionEl) return;
    openTaskDetail(actionEl.dataset.id);
  });

  approvalsListEl.addEventListener('click', (e) => {
    const actionEl = e.target.closest('[data-action]');
    if (!actionEl) return;
    const action = actionEl.dataset.action;
    const id = actionEl.dataset.id;
    if (action === 'toggle-approval') {
      toggleApprovalExpand(id);
    } else if (action === 'approve-approval') {
      handleApprovalDecision(id, 'approve', actionEl);
    } else if (action === 'deny-approval') {
      handleApprovalDecision(id, 'deny', actionEl);
    } else if (action === 'revoke-approval' || action === 'withdraw-approval') {
      const verb = action === 'revoke-approval' ? 'revoke' : 'withdraw';
      state.hub.post(`/approvals/${encodeURIComponent(id)}/${verb}`, {})
        .then(() => refreshApprovals())
        .catch((e) => showError('approvals', `操作失败: ${errMsg(e)}`));
    }
  });

  approvalFilterChipsEl.addEventListener('click', (e) => {
    const btn = e.target.closest('.chip-btn');
    if (!btn) return;
    state.approvalFilter = btn.dataset.filter;
    approvalFilterChipsEl.querySelectorAll('.chip-btn').forEach((b) => b.classList.toggle('active', b === btn));
    renderApprovals();
  });


  newTaskBtn.addEventListener('click', openTaskModal);
  taskModal.querySelector('[data-action="cancel-task"]').addEventListener('click', closeTaskModal);
  taskForm.addEventListener('submit', handleTaskSubmit);

}

async function init() {
  const settings = await getSettings();
  const configured = !!(settings && settings.hubUrl && settings.apiKey);
  unconfiguredEl.classList.toggle('hidden', configured);
  mainEl.classList.toggle('hidden', !configured);
  state.prefs = await getPrefs();
  applyAppearance();
  if (!configured) return;
  state.tenantId = settings.tenantId ?? null;
  state.hubUrl = settings.hubUrl;
  hubAddressEl.textContent = state.hubUrl;
  hubAddressEl.title = state.hubUrl;
  state.hub = new HubClient({
    baseUrl: settings.hubUrl,
    apiKey: settings.apiKey,
  });
  bindEvents();
  renderSseButton();
  startEventStream(settings.hubUrl, settings.apiKey);
  // 起始 tab: 系统通知点开带 ?tab=approvals 优先, 否则按"启动时打开"。
  const tabParam = new URLSearchParams(location.search).get('tab');
  const start = TAB_NAMES.includes(tabParam) ? tabParam : (state.prefs.startPage || 'agents');
  activateTab(TAB_NAMES.includes(start) ? start : 'agents');
  // 批准角标与成员状态不论起始 tab 都要有数据。
  if (state.activeTab !== 'agents') refreshAgents();
  if (state.prefs.restoreLastSession && state.prefs.lastConvAgentId) {
    openConversation(state.prefs.lastConvAgentId);
  }
  checkForUpdate({ silent: true });
}

document.addEventListener('DOMContentLoaded', init);
window.addEventListener('unload', () => {
  stopPolling();
  stopEventStream();
});
