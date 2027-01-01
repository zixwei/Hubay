// popup 拆分 (move-only): popup-palette.js 域, 由 popup.js 按域逐字拆出。
import { escapeHtml, paletteInputEl, paletteListEl, paletteModalEl, state } from './popup-core.js';
import { REFRESHERS, activateTab } from './popup-realtime.js';
import { openSettings } from './popup-settings.js';
import { openTaskModal } from './popup-tasks.js';
import { checkForUpdate } from './popup-update.js';

/* ---------------- 命令面板 ---------------- */

export const PALETTE_COMMANDS = [
  { label: '切到 Agents', run: () => activateTab('agents') },
  { label: '切到 连接器', run: () => activateTab('connectors') },
  { label: '切到 任务', run: () => activateTab('tasks') },
  { label: '切到 批准', run: () => activateTab('approvals') },
  { label: '新建任务', run: () => { activateTab('tasks'); openTaskModal(); } },
  { label: '刷新当前页', run: () => refreshActive() },
  { label: '打开设置', run: () => openSettings() },
  { label: '检查更新', run: () => { openSettings(); checkForUpdate(); } },
];

export function visiblePaletteIndexes() {
  const q = paletteInputEl.value.trim().toLowerCase();
  return PALETTE_COMMANDS.map((c, i) => i).filter((i) => !q || PALETTE_COMMANDS[i].label.toLowerCase().includes(q));
}

export function renderPalette() {
  const idx = visiblePaletteIndexes();
  paletteListEl.innerHTML = idx.length
    ? idx.map((i) => `<button type="button" class="palette-item" data-index="${i}">${escapeHtml(PALETTE_COMMANDS[i].label)}</button>`).join('')
    : '<p class="placeholder">没有匹配的命令</p>';
}

export function openPalette() {
  paletteInputEl.value = '';
  renderPalette();
  paletteModalEl.classList.remove('hidden');
  paletteInputEl.focus();
}

export function closePalette() {
  paletteModalEl.classList.add('hidden');
}

export function runPalette(index) {
  const cmd = PALETTE_COMMANDS[index];
  closePalette();
  if (cmd) cmd.run();
}

export function refreshActive() {
  const refresher = REFRESHERS[state.activeTab];
  if (refresher) refresher();
}
