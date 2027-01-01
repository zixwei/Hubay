// popup 拆分 (move-only): popup-update.js 域, 由 popup.js 按域逐字拆出。
import { escapeHtml, updateDownloadBtn, updateModalEl, updateNotesEl, updateStatusEl, updateTitleEl } from './popup-core.js';
import { renderSettings } from './popup-settings.js';

/* ---------------- 软件更新 (§4.12: 手动更新, 不上架应用商店, 无自动更新) ---------------- */

// 版本清单 URL: 与 Windows 端 kUpdateManifestUrl 取同一个值。清单尚未建立, 留空 = "未找到版本清单"。
export const UPDATE_MANIFEST_URL = '';
export const UPDATE_SNOOZE_KEY = 'agentFleetUpdateSnooze';
export const updateState = { status: 'idle', info: null, error: null, downloadId: null };

export function currentVersion() {
  return chrome.runtime.getManifest().version;
}

export function compareVersions(a, b) {
  const pa = String(a).split('.').map((s) => Number.parseInt(s, 10) || 0);
  const pb = String(b).split('.').map((s) => Number.parseInt(s, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] || 0;
    const y = pb[i] || 0;
    if (x !== y) return x - y;
  }
  return 0;
}

export function updateStatusText() {
  switch (updateState.status) {
    case 'checking': return '正在检查…';
    case 'upToDate': return '已是最新版本';
    case 'notFound': return '未找到版本清单';
    case 'available': return `有新版本 v${updateState.info.version}`;
    case 'downloading': return '正在下载新包…';
    case 'downloaded': return '新包已下载, 请手动重载插件';
    case 'failed': return `下载失败, 当前版本保持不变: ${updateState.error || '未知原因'}`;
    default: return '尚未检查';
  }
}

export function updateGroupHtml() {
  const notes = updateState.info && updateState.info.notes;
  return `
<section class="set-group glass"><h4>软件更新</h4>
<div class="set-row"><span>当前版本</span><span>v${escapeHtml(currentVersion())}</span></div>
<div class="set-row"><span>状态</span><span class="set-value" title="${escapeHtml(updateStatusText())}">${escapeHtml(updateStatusText())}</span></div>
${notes ? `<div class="hint-text">新版本说明: ${escapeHtml(notes)}</div>` : ''}
<div class="set-actions">
<button type="button" class="secondary" data-action="check-update">检查更新</button>
<button type="button" class="primary" data-action="open-update" ${updateState.info ? '' : 'disabled'}>下载新包</button>
</div>
</section>`;
}

export function getSnoozedVersion() {
  return new Promise((resolve) => {
    chrome.storage.local.get([UPDATE_SNOOZE_KEY], (r) => resolve(r && r[UPDATE_SNOOZE_KEY]));
  });
}

// 清单键名 version / notes / chrome_zip_url 为暂定, 须与 xuse 建立的清单对齐; 不编清单内容。
export async function checkForUpdate({ silent = false } = {}) {
  updateState.error = null;
  if (!UPDATE_MANIFEST_URL) {
    updateState.status = 'notFound';
    updateState.info = null;
    renderSettings();
    return;
  }
  updateState.status = 'checking';
  renderSettings();
  try {
    const res = await fetch(UPDATE_MANIFEST_URL, { cache: 'no-store' });
    if (!res.ok) throw new Error(String(res.status));
    const m = await res.json();
    const version = m && typeof m.version === 'string' ? m.version : null;
    const zip = m && typeof m.chrome_zip_url === 'string' ? m.chrome_zip_url : null;
    if (!version || !zip) {
      updateState.status = 'notFound';
      updateState.info = null;
    } else if (compareVersions(version, currentVersion()) <= 0) {
      updateState.status = 'upToDate';
      updateState.info = null;
    } else {
      updateState.status = 'available';
      updateState.info = { version, notes: typeof m.notes === 'string' ? m.notes : '', zip };
    }
  } catch (e) {
    updateState.status = 'notFound';
    updateState.info = null;
  }
  renderSettings();
  if (updateState.status !== 'available') return;
  if (silent && (await getSnoozedVersion()) === updateState.info.version) return;
  openUpdateModal();
}

export function renderUpdateModal() {
  const info = updateState.info;
  updateTitleEl.textContent = info ? `发现新版本 v${info.version}` : '软件更新';
  updateNotesEl.textContent = info && info.notes ? `更新内容: ${info.notes}` : '更新内容: 未知';
  let status = '';
  if (updateState.status === 'downloading') status = '正在下载新包…';
  if (updateState.status === 'downloaded') {
    status = '新包 ZIP 已下载。请手动重载插件: 1) 把 ZIP 解压, 覆盖当前插件所在目录; '
      + '2) 打开 chrome://extensions; 3) 找到 Octopus, 点「重载」。';
  }
  if (updateState.status === 'failed') status = `下载失败, 当前版本保持不变: ${updateState.error || '未知原因'}`;
  updateStatusEl.textContent = status;
  updateDownloadBtn.disabled = !info || updateState.status === 'downloading';
}

export function openUpdateModal() {
  renderUpdateModal();
  updateModalEl.classList.remove('hidden');
}

export function closeUpdateModal() {
  updateModalEl.classList.add('hidden');
}

export function downloadUpdate() {
  const info = updateState.info;
  if (!info) return;
  updateState.status = 'downloading';
  updateState.error = null;
  renderUpdateModal();
  chrome.downloads.download({ url: info.zip, saveAs: false }, (id) => {
    if (chrome.runtime.lastError || id === undefined) {
      updateState.status = 'failed';
      updateState.error = chrome.runtime.lastError ? chrome.runtime.lastError.message : '未知原因';
      renderUpdateModal();
      renderSettings();
      return;
    }
    updateState.downloadId = id;
  });
}

chrome.downloads.onChanged.addListener((delta) => {
  if (delta.id !== updateState.downloadId || !delta.state) return;
  if (delta.state.current === 'complete') {
    updateState.status = 'downloaded';
  } else if (delta.state.current === 'interrupted') {
    updateState.status = 'failed';
    updateState.error = (delta.error && delta.error.current) || '下载中断';
  } else {
    return;
  }
  renderUpdateModal();
  renderSettings();
});
