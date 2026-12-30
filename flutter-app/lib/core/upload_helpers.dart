/// 上传共用件 (core 共用层, 无 UI 依赖): 单文件上限 / 分块大小 /
/// 按扩展名取 MIME / 文件大小显示。原在 pages/agents_page.dart,
/// files_page 与 group_chat_pane 跨页 import 页面文件取用, 违反
/// 代码地图「共用代码不进页面文件 / pages 不互引」, 故抽到 core。
/// 显示口径与搬运前逐字一致 (move-only)。

/// 发文件 (#ejjauf): 单文件上限 / 分块大小 (两端一致)。
const int kUploadMaxBytes = 10 * 1024 * 1024;
const int kUploadChunkBytes = 256 * 1024;

/// 按扩展名取常见 MIME, 未知回退 application/octet-stream (两端同一张表)。
const Map<String, String> kUploadMimeByExt = <String, String>{
  'txt': 'text/plain',
  'md': 'text/markdown',
  'csv': 'text/csv',
  'json': 'application/json',
  'xml': 'application/xml',
  'html': 'text/html',
  'htm': 'text/html',
  'pdf': 'application/pdf',
  'zip': 'application/zip',
  'png': 'image/png',
  'jpg': 'image/jpeg',
  'jpeg': 'image/jpeg',
  'gif': 'image/gif',
  'webp': 'image/webp',
  'svg': 'image/svg+xml',
  'doc': 'application/msword',
  'docx':
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'xls': 'application/vnd.ms-excel',
  'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'ppt': 'application/vnd.ms-powerpoint',
  'pptx':
      'application/vnd.openxmlformats-officedocument.presentationml.presentation',
};

String uploadMimeFor(String fileName) {
  final int dot = fileName.lastIndexOf('.');
  if (dot < 0 || dot == fileName.length - 1) return 'application/octet-stream';
  return kUploadMimeByExt[fileName.substring(dot + 1).toLowerCase()] ??
      'application/octet-stream';
}

/// 文件大小显示 (B / KB / MB) 单一源: 原 models.formatFileSize 与
/// agents_page.formatUploadSize 两份逐字重复, 合并为此一处。
String formatFileSize(int bytes) {
  if (bytes < 1024) return '$bytes B';
  if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
  return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
}
