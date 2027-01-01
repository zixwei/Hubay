// popup 拆分 (move-only): popup-connectors.js 域, 由 popup.js 按域逐字拆出。
import { clearError, connectorsListEl, dataCache, errMsg, escapeHtml, isConnectorEnabled, showError, state, toArray } from './popup-core.js';

/* ---------------- Connectors ---------------- */

export function renderConnectors() {
  if (!connectorsListEl) return;
  if (!dataCache.connectors.length) {
    connectorsListEl.innerHTML = '<p class="placeholder">暂无连接器</p>';
    return;
  }
  connectorsListEl.innerHTML = dataCache.connectors.map((conn) => {
    const id = conn.connector_id ?? conn.id ?? '';
    const vendor = conn.vendor ?? '-';
    const apiType = conn.api_type ?? '-';
    const endpoint = conn.endpoint ?? '-';
    const enabled = isConnectorEnabled(conn);
    const statusText = enabled ? '已启用' : '已停用';
    const statusCls = enabled ? 'chip-active' : 'chip-danger';
    return `
<div class="card connector-card">
<div class="card-row">
<div class="card-main">
<div class="card-title">${escapeHtml(id)}</div>
<div class="card-sub">${escapeHtml(vendor)} · ${escapeHtml(apiType)}</div>
<div class="card-sub">${escapeHtml(endpoint)}</div>
</div>
<div class="card-side"><span class="chip ${statusCls}">${statusText}</span></div>
</div>
</div>
`;
  }).join('');
}

export async function refreshConnectors() {
  try {
    const res = await state.hub.listConnectors();
    dataCache.connectors = toArray(res);
    clearError('connectors');
    renderConnectors();
  } catch (e) {
    showError('connectors', `加载连接器列表失败: ${errMsg(e)}`);
  }
}
