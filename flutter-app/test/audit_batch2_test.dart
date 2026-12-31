import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/l10n.dart';
import 'package:octopus/core/models.dart';

void main() {
  test('TimelineDelivery accepts numeric string attempts', () {
    final TimelineDelivery d = TimelineDelivery.fromJson(<String, dynamic>{
      'delivery_id': 'd1',
      'attempts': '3',
      'max_attempts': '5',
    });
    expect(d.attempts, 3);
    expect(d.maxAttempts, 5);
  });

  test('missingTranslations stays bounded', () {
    appLanguage.value = 'en';
    missingTranslations.clear();
    for (int i = 0; i < 600; i++) {
      tr('missing-$i');
    }
    expect(missingTranslations.length, lessThanOrEqualTo(500));
    missingTranslations.clear();
    appLanguage.value = 'zh-CN';
  });
}
