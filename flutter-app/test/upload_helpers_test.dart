import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/upload_helpers.dart';

void main() {
  test('formatFileSize 原两处口径 (B / KB / MB, 一位小数)', () {
    expect(formatFileSize(0), '0 B');
    expect(formatFileSize(512), '512 B');
    expect(formatFileSize(1023), '1023 B');
    expect(formatFileSize(1024), '1.0 KB');
    expect(formatFileSize(2048), '2.0 KB');
    expect(formatFileSize(1024 * 1024), '1.0 MB');
    expect(formatFileSize(25 * 1024 * 1024), '25.0 MB');
    expect(formatFileSize(kUploadMaxBytes), '10.0 MB');
  });

  test('uploadMimeFor 扩展名大小写不敏感, 未知回退 octet-stream', () {
    expect(uploadMimeFor('a.txt'), 'text/plain');
    expect(uploadMimeFor('报告.PDF'), 'application/pdf');
    expect(uploadMimeFor('a.tar.zip'), 'application/zip');
    expect(uploadMimeFor('noext'), 'application/octet-stream');
    expect(uploadMimeFor('trailing.'), 'application/octet-stream');
    expect(uploadMimeFor('a.unknownext'), 'application/octet-stream');
  });

  test('上传上限 / 分块常量原值', () {
    expect(kUploadMaxBytes, 10 * 1024 * 1024);
    expect(kUploadChunkBytes, 256 * 1024);
  });
}
