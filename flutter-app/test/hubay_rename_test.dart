import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/account_profile.dart';

/// 改名 Hubay 数据无损钉子: 显示名全换, 身份与数据落点全保留。
/// AppId / 安装目录 / %APPDATA%\Octopus 任一被改, 已装用户升级
/// 就会变成双装或丢数据, 这里逐条钉死。
void main() {
  test('数据路径仍是 %APPDATA%\\Octopus, 不随改名搬家', () {
    expect(legacyHubDataDir(r'C:\Users\x\AppData\Roaming'),
        r'C:\Users\x\AppData\Roaming\Octopus\hub');
    const AccountDataLayout layout = AccountDataLayout(
      appDataDir: r'C:\Users\x\AppData\Roaming',
      profile: AccountProfileId.local,
    );
    expect(layout.rootDir,
        r'C:\Users\x\AppData\Roaming\Octopus\accounts\local');
    expect(layout.hubDataDir, endsWith(r'\Octopus\accounts\local\hub'));
  });

  test('installer: AppId/安装目录不变, 显示名与快捷方式改 Hubay', () {
    final String iss = File('windows/installer.iss').readAsStringSync();
    expect(iss, contains('AppId={{E54AA968-F2DB-4527-B17F-E579CC0E69CE}'));
    expect(iss, contains(r'DefaultDirName={localappdata}\Octopus'));
    expect(iss, contains('AppName=Hubay'));
    expect(iss, contains('UninstallDisplayName=Hubay'));
    expect(iss, contains(r'{autoprograms}\Hubay'));
    expect(iss, contains(r'{autodesktop}\Hubay'));
    expect(iss, contains(r'{autoprograms}\Octopus.lnk'));
    expect(iss, contains('hubay-setup-'));
    expect(iss, isNot(contains('AppName=Octopus')));
  });

  test('Runner.rc: 任务栏/文件属性产品名 Hubay, exe 名不变', () {
    final String rc = File('windows/runner/Runner.rc').readAsStringSync();
    expect(rc, contains('"ProductName", "Hubay"'));
    expect(rc, contains('"FileDescription", "Hubay"'));
    expect(rc, contains('"OriginalFilename", "agent_fleet.exe"'));
  });
}
