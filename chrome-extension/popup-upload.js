// popup 拆分 (move-only): popup-upload.js 域, 由 popup.js 按域逐字拆出。
import { clearError, convFileBtn, convFileInput, convSendBtn, errMsg, showError, state } from './popup-core.js';
import { taskIdOf } from './popup-agents.js';
import { conv, dispatchFromConversation } from './popup-conv.js';

/* ---------------- 发文件 (#ejjauf, 分块上传到 Hub 产出物链路) ---------------- */

export const UPLOAD_MAX_BYTES = 10 * 1024 * 1024;
export const UPLOAD_CHUNK_BYTES = 256 * 1024;
// 按扩展名取常见 MIME, 未知回退 application/octet-stream (与 Flutter 同一张表)。
export const UPLOAD_MIME_BY_EXT = {
  txt: 'text/plain',
  md: 'text/markdown',
  csv: 'text/csv',
  json: 'application/json',
  xml: 'application/xml',
  html: 'text/html',
  htm: 'text/html',
  pdf: 'application/pdf',
  zip: 'application/zip',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  svg: 'image/svg+xml',
  doc: 'application/msword',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xls: 'application/vnd.ms-excel',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  ppt: 'application/vnd.ms-powerpoint',
  pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
};

export function uploadMimeFor(name) {
  const dot = name.lastIndexOf('.');
  if (dot < 0 || dot === name.length - 1) return 'application/octet-stream';
  return UPLOAD_MIME_BY_EXT[name.slice(dot + 1).toLowerCase()] || 'application/octet-stream';
}

export function formatUploadSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function readFileAsArrayBuffer(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error || new Error('读取文件失败'));
    reader.readAsArrayBuffer(file);
  });
}

export function bytesToBase64(bytes) {
  let binary = '';
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
  }
  return btoa(binary);
}

export async function sha256Hex(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

export function setUploadUi(uploading, label) {
  conv.uploading = uploading;
  convFileBtn.disabled = uploading;
  convSendBtn.disabled = uploading || conv.sending;
  convFileBtn.title = label || '发文件';
}

export function handleConvFileClick() {
  if (conv.uploading || conv.sending || !conv.agentId) return;
  convFileInput.value = '';
  convFileInput.click();
}

// 选单个文件 -> (无当前任务先按既有模式派发) -> 分块上传 -> complete -> task.body 通知 agent。
// 任一步失败即停并 showError('conv'), 不调 complete, 不发通知。
export async function handleConvFileChosen() {
  const file = convFileInput.files && convFileInput.files[0];
  convFileInput.value = '';
  if (!file || conv.uploading || !conv.agentId) return;
  clearError('conv');
  const fileName = file.name;
  if (file.size > UPLOAD_MAX_BYTES) {
    showError('conv', `发文件失败: 文件超过 ${formatUploadSize(UPLOAD_MAX_BYTES)} 上限 (${formatUploadSize(file.size)})`);
    return;
  }
  const agentId = conv.agentId;
  let stage = '读取文件';
  setUploadUi(true, `准备上传 ${fileName}`);
  try {
    const bytes = new Uint8Array(await readFileAsArrayBuffer(file));
    let taskId = conv.taskId;
    if (!taskId) {
      stage = '派发';
      const result = await dispatchFromConversation(`发文件: ${fileName}`, fileName);
      if (!result.ok) {
        showError('conv', `发文件失败: ${result.message}`);
        return;
      }
      taskId = result.task ? taskIdOf(result.task) : null;
      if (!taskId) {
        showError('conv', '发文件失败: 派发成功但未拿到任务 ID, 请在任务列表确认后重试');
        return;
      }
    }
    const contentType = uploadMimeFor(fileName);
    stage = '创建产出物';
    const created = await state.hub.createTaskArtifact(taskId, { content_type: contentType, total_size: bytes.length });
    const artifactId = created && (created.artifact_id ?? (created.artifact && created.artifact.artifact_id));
    if (!artifactId) {
      showError('conv', '发文件失败: Hub 未返回 artifact_id');
      return;
    }
    const total = bytes.length ? Math.ceil(bytes.length / UPLOAD_CHUNK_BYTES) : 1;
    for (let index = 0; index < total; index++) {
      const chunk = bytes.subarray(index * UPLOAD_CHUNK_BYTES, Math.min((index + 1) * UPLOAD_CHUNK_BYTES, bytes.length));
      stage = `上传第 ${index + 1}/${total} 块`;
      setUploadUi(true, `上传 ${fileName} ${index + 1}/${total}`);
      await state.hub.uploadTaskArtifactChunk(taskId, artifactId, {
        index,
        sha256: await sha256Hex(chunk),
        size: chunk.length,
        lastChunk: index === total - 1,
        content_type: contentType,
        data: bytesToBase64(chunk),
      });
    }
    stage = '完成校验';
    const done = await state.hub.completeTaskArtifact(taskId, artifactId);
    const status = String((done && (done.status ?? (done.artifact && done.artifact.status))) ?? '');
    if (status && status !== 'COMPLETED') {
      showError('conv', `发文件失败: 上传未完成 (${status})`);
      return;
    }
    stage = '通知 agent';
    await state.hub.sendTaskMessage(taskId, {
      sender_agent_id: 'console',
      recipient_agent_id: agentId,
      event_type: 'task.body',
      payload: { text: `已发送文件 ${fileName} (${formatUploadSize(bytes.length)}, artifact_id ${artifactId})` },
    });
  } catch (e) {
    showError('conv', `发文件失败 (${stage}): ${errMsg(e)}`);
  } finally {
    setUploadUi(false);
  }
}

export async function handleConvStop() {
  if (!conv.taskId) return;
  if (!confirm('确定终止当前任务吗?')) return;
  try {
    clearError('conv');
    await state.hub.setTaskStatus(conv.taskId, { status: 'cancelled' });
  } catch (e) {
    showError('conv', `终止任务失败: ${errMsg(e)}`);
  }
}
