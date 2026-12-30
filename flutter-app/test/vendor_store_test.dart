import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/vendor_logos.dart' as logos;
import 'package:octopus/core/vendor_store.dart';

void main() {
  test('vendor_store 直接 import 与 vendor_logos re-export 同一实现', () {
    expect(parsePaneWidths('{"contacts":316,"board":304}'),
        <String, double>{'contacts': 316, 'board': 304});
    expect(logos.parsePaneWidths('{"contacts":316}'),
        parsePaneWidths('{"contacts":316}'));
    expect(parsePaneWidths('not json'), isEmpty);
    expect(parsePaneWidths(null), isEmpty);
    expect(VendorStore.defaultMainSlot, logos.VendorStore.defaultMainSlot);
    expect(identical(vendorStoreProvider, logos.vendorStoreProvider), isTrue);
  });
}
