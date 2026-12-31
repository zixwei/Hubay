<#
.SYNOPSIS
  Build the embedded Hub payload that the Windows installer ships.

.DESCRIPTION
  Produces <OutDir> (CI: flutter-app\build\windows\x64\runner\Release\hub, so
  both the windows-client artifact and the installer carry it):

    python\                     CPython embeddable runtime, pinned version + SHA-256
    python\python3XX._pth       import path: stdlib zip, site-packages, ..\fleet-kit, ..
    python\Lib\site-packages\   wheels for fleet-kit\requirements.lock (hash-verified)
    fleet-kit\                  app\, scripts\gen_keys.py, start_hub.py, embedded_hub.py,
                                mcp_server.py (stdio MCP facade for external hosts)
    octopus\                    repo-root P0 package (app\_p0_path.py finds it at ..\octopus)
    payload.json                versions, for support and the size report

  The ._pth file puts the runtime in isolated mode: PYTHONPATH / PYTHONHOME and
  any Python the user has installed are ignored. Everything is compiled to
  .pyc here; the app runs the Hub with -B, so nothing is written into the
  install directory at runtime.

  Needs a host CPython of the same minor version on PATH for pip (CI:
  actions/setup-python 3.12). Wheels only (--only-binary=:all:).
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)] [string] $OutDir,
  [string] $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
  [string] $PythonVersion = '3.12.10',
  # SHA-256 of python-3.12.10-embed-amd64.zip (python.org; its published MD5
  # fe8ef205f2e9c3ba44d0cf9954e1abd3 matches the same file).
  [string] $PythonSha256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3',
  [string] $HostPython = 'python',
  # 远程连接隧道 (docs/tunnel-connect.md): Cloudflare Quick Tunnel 客户端,
  # 固定版本 + SHA-256 校验 (digest 与 GitHub release 资产一致)。
  [string] $CloudflaredVersion = '2026.12.0',
  [string] $CloudflaredSha256 = 'd0e5ea55d46d0d28e5b55029f5a960b08751594634eb75e43652aeeb0082bcba'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# Test tools are not shipped: pytest/pytest-cov live in
# requirements-dev.txt (G4), so the production lock needs no exclusion
# filtering here.
# mcp IS shipped: the facade (fleet-kit\mcp_server.py) runs on this same
# embedded interpreter, so an MCP host config can point at
# <install>\hub\python\python.exe + <install>\hub\fleet-kit\mcp_server.py
# with no repo checkout and no system Python. On Windows mcp pulls pywin32
# (mcp/__init__ imports the stdio client, which imports win32api), and
# pywin32 wires its DLLs through a site .pth hook -- hence 'import site'
# in the ._pth file below, which makes the isolated runtime process
# site-packages .pth files. The import check at the end proves the chain.

function Invoke-Checked([string] $What, [scriptblock] $Block) {
  & $Block
  if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}

$v = $PythonVersion.Split('.')
$tag = "$($v[0])$($v[1])"           # 312
$minor = "$($v[0]).$($v[1])"        # 3.12

$hostMinor = (& $HostPython -c "import sys; print('%d.%d' % sys.version_info[:2])").Trim()
if ($hostMinor -ne $minor) { throw "host Python is $hostMinor, payload needs $minor (wheel ABI must match)" }

if (Test-Path -LiteralPath $OutDir) { Remove-Item -LiteralPath $OutDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("octopus-hub-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $tmp | Out-Null

try {
  # 1. Runtime, verified before it is unpacked.
  $zipName = "python-$PythonVersion-embed-amd64.zip"
  $zip = Join-Path $tmp $zipName
  $url = "https://www.python.org/ftp/python/$PythonVersion/$zipName"
  Write-Host "Downloading $url"
  Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
  if ($actual -ne $PythonSha256.ToLowerInvariant()) {
    throw "SHA-256 mismatch for ${zipName}: expected $PythonSha256, got $actual"
  }
  $py = Join-Path $OutDir 'python'
  Expand-Archive -LiteralPath $zip -DestinationPath $py
  $pyexe = Join-Path $py 'python.exe'

  # 2. Import path (relative to the python\ directory).
  # 'import site' last: process site-packages .pth hooks (pywin32's DLL
  # wiring for the MCP facade). Isolated mode still ignores PYTHONPATH /
  # PYTHONHOME and the user site; only this payload's site-packages runs.
  $pth = @("python$tag.zip", '.', 'Lib\site-packages', '..\fleet-kit', '..', 'import site')
  Set-Content -LiteralPath (Join-Path $py "python$tag._pth") -Value $pth -Encoding ascii

  # 3. Dependencies: wheels only, for this exact runtime, hash-verified
  # against the production lock (G4; universal lock carries the Windows
  # wheel hashes incl. pywin32).
  $req = Join-Path $RepoRoot 'fleet-kit\requirements.lock'
  Write-Host "Hub requirements lock: $req"
  $site = Join-Path $py 'Lib\site-packages'
  Invoke-Checked 'pip install' {
    & $HostPython -m pip install --disable-pip-version-check --no-cache-dir --no-compile `
      --require-hashes --only-binary=:all: --platform win_amd64 --implementation cp --python-version $minor `
      --target $site -r $req
  }
  # Console-script launchers point at the CI interpreter: useless here.
  $bin = Join-Path $site 'bin'
  if (Test-Path -LiteralPath $bin) { Remove-Item -LiteralPath $bin -Recurse -Force }

  # Size slimming. Evidence (2026-12-31, wheels from requirements.lock):
  # the repo imports no win32 module at all; mcp's stdio client imports
  # only pywintypes/win32api/win32con/win32job (mcp/os/win32/utilities.py).
  # First cut (#643, deterministic redundancy): PyWin32.chm is the help
  # file, pythonwin\ is the pywin32 IDE (pywin32.pth listing it is harmless
  # once gone: site silently skips missing .pth paths), *.lib are link-time
  # import libraries, *.pyi are type stubs, and the test/demo/sample/
  # benchmark dirs are not imported by any shipped code (the only
  # jsonschema.tests importers are jsonschema\benchmarks, pruned too).
  # Second cut (muse approved 2026-12-31 10:00 ET): win32comext\ whole,
  # win32com\ + adodbapi\ + isapi\ whole, and the unused win32\*.pyd
  # explicit list below (only win32api.pyd + win32job.pyd stay; win32con
  # is win32\lib\win32con.py and pywintypes is win32\lib\pywintypes.py,
  # both kept, as are pywin32_system32\pythoncom312.dll +
  # pywintypes312.dll and the pywin32.pth bootstrap). After this cut
  # win32com.shell and friends are unavailable in the payload by design.
  # Measured on the locked pywin32 312 wheel, incremental over #643:
  # win32comext 2,732,299 B, win32com+adodbapi+isapi 880,804 B, unused
  # win32 *.pyd 1,698,816 B (30 files; _win32sysloader.pyd stays:
  # win32\lib\pywintypes.py imports it to locate pywintypes312.dll,
  # proven by CI import check); total 5,311,919 B unpacked, plus
  # the .pyc compileall no longer emits for the deleted .py files. The
  # import check in step 6 (now incl. win32api/win32con/win32job/
  # pywintypes) and hub_smoke.ps1 in CI prove the payload still runs.
  # Third cut (muse approved the verification method in #645, 2026-12-31):
  # .py/.pyc duplication in site-packages, implemented in step 5b below.
  # Fourth cut (muse dispatched 2026-12-31 11:45 ET): python312.zip
  # stdlib trimming item by item per the #645 verification method B,
  # implemented in step 5c below (one commit per item/group).
  # Still NOT pruned: cloudflared (owner decision pending).
  $pruneGroups = [ordered]@{
    'deterministic redundancy (#643)' = @(
      'PyWin32.chm', 'pythonwin', 'pywin32-312.data',
      'win32\test', 'win32\Demos',
      'jsonschema\tests', 'jsonschema\benchmarks', 'referencing\tests',
      'certifi\tests', 'jsonschema_specifications\tests'
    )
    'win32comext whole' = @('win32comext')
    'win32com+adodbapi+isapi whole' = @('win32com', 'adodbapi', 'isapi')
  }
  $prunedBytes = 0
  foreach ($group in $pruneGroups.GetEnumerator()) {
    $groupBytes = 0
    foreach ($rel in $group.Value) {
      $p = Join-Path $site $rel
      if (Test-Path -LiteralPath $p) {
        $sum = (Get-ChildItem -LiteralPath $p -Recurse -File -Force |
          Measure-Object -Sum Length).Sum
        if ($null -ne $sum) { $groupBytes += $sum }
        Remove-Item -LiteralPath $p -Recurse -Force
      }
    }
    $prunedBytes += $groupBytes
    Write-Host ("Pruned {0}: {1:N0} bytes unpacked" -f $group.Key, $groupBytes)
  }
  # Unused win32 *.pyd, explicit list (keep win32api.pyd + win32job.pyd
  # + _win32sysloader.pyd, pywintypes.py's DLL locator).
  # A future pywin32 wheel adding a new .pyd keeps it until reviewed here.
  $prunePyd = @(
    '_winxptheme.pyd', 'mmapfile.pyd', 'odbc.pyd',
    'perfmon.pyd', 'servicemanager.pyd', 'timer.pyd', 'win32clipboard.pyd',
    'win32console.pyd', 'win32cred.pyd', 'win32crypt.pyd', 'win32event.pyd',
    'win32evtlog.pyd', 'win32file.pyd', 'win32gui.pyd', 'win32help.pyd',
    'win32inet.pyd', 'win32lz.pyd', 'win32net.pyd', 'win32pdh.pyd',
    'win32pipe.pyd', 'win32print.pyd', 'win32process.pyd',
    'win32profile.pyd', 'win32ras.pyd', 'win32security.pyd',
    'win32service.pyd', 'win32trace.pyd', 'win32transaction.pyd',
    'win32ts.pyd', 'win32wnet.pyd'
  )
  $pydBytes = 0
  foreach ($name in $prunePyd) {
    $p = Join-Path $site "win32\$name"
    if (Test-Path -LiteralPath $p) {
      $pydBytes += (Get-Item -LiteralPath $p).Length
      Remove-Item -LiteralPath $p -Force
    }
  }
  $prunedBytes += $pydBytes
  Write-Host ("Pruned unused win32 *.pyd ({0} listed): {1:N0} bytes unpacked" -f $prunePyd.Count, $pydBytes)
  $stubBytes = 0
  Get-ChildItem -LiteralPath $site -Recurse -File -Force |
    Where-Object { $_.Extension -in '.lib', '.pyi' } |
    ForEach-Object { $stubBytes += $_.Length; Remove-Item -LiteralPath $_.FullName -Force }
  $prunedBytes += $stubBytes
  Write-Host ("Pruned *.lib/*.pyi: {0:N0} bytes unpacked" -f $stubBytes)
  Write-Host ("Pruned total: {0:N0} bytes ({1:N1} MB) unpacked" -f $prunedBytes, ($prunedBytes / 1MB))
  # Guard: the approved deletions really happened, the keepers really stayed.
  foreach ($gone in @('win32comext', 'win32com', 'adodbapi', 'isapi')) {
    if (Test-Path -LiteralPath (Join-Path $site $gone)) { throw "prune failed: $gone still in payload" }
  }
  foreach ($keep in @('win32\win32api.pyd', 'win32\win32job.pyd',
                      'win32\_win32sysloader.pyd',
                      'win32\lib\win32con.py', 'win32\lib\pywintypes.py',
                      'pywin32_system32\pywintypes312.dll',
                      'pywin32_system32\pythoncom312.dll')) {
    if (-not (Test-Path -LiteralPath (Join-Path $site $keep))) { throw "prune overreach: $keep missing from payload" }
  }

  # 4. Hub code (no tests, demo files, databases or caches from a dev checkout).
  $fk = Join-Path $OutDir 'fleet-kit'
  New-Item -ItemType Directory -Path (Join-Path $fk 'scripts') -Force | Out-Null
  Copy-Item -LiteralPath (Join-Path $RepoRoot 'fleet-kit\app') -Destination (Join-Path $fk 'app') -Recurse
  Copy-Item -LiteralPath (Join-Path $RepoRoot 'fleet-kit\scripts\gen_keys.py') -Destination (Join-Path $fk 'scripts')
  foreach ($f in @('start_hub.py', 'embedded_hub.py', 'mcp_server.py', 'requirements.txt', 'requirements.lock')) {
    Copy-Item -LiteralPath (Join-Path $RepoRoot "fleet-kit\$f") -Destination $fk
  }
  $p0 = Join-Path $OutDir 'octopus'
  Copy-Item -LiteralPath (Join-Path $RepoRoot 'octopus') -Destination $p0 -Recurse
  Get-ChildItem -LiteralPath $fk, $p0 -Recurse -Force |
    Where-Object { $_.Name -eq '__pycache__' -or $_.Extension -in '.pyc', '.db' -or $_.Name -like '.demo-*' } |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

  # 5. Precompile with the embedded interpreter itself (its own magic number).
  #    fleet-kit/octopus keep .py + .pyc (entry scripts are referenced by
  #    path); site-packages compiles legacy-layout (.pyc beside .py) so
  #    step 5b can drop the .py half: __pycache__ .pyc is NOT importable
  #    without its source, legacy .pyc is (sourceless distribution).
  Invoke-Checked 'compileall fleet-kit/octopus' { & $pyexe -m compileall -q $fk $p0 }
  Invoke-Checked 'compileall site-packages (legacy, all must compile)' {
    & $pyexe -B -c "import compileall, sys; ok = compileall.compile_dir(sys.argv[1], quiet=1, legacy=True); sys.exit(0 if ok else 1)" $site
  }

  # 5b. Third cut: site-packages .py+.pyc duplication, keep .pyc only
  #     (verification method approved by muse in #645). Whitelist from
  #     grepping the locked wheels for getsource|inspect.getfile|
  #     __file__.*\.py|open\(.*\.py: anyio (_lazyimport getsource),
  #     pydantic (_docs_extraction getsourcelines), fastapi (routing
  #     getsourcefile) keep their .py; the win32\lib keepers from the
  #     second cut (pywintypes/win32con) plus pywin32_bootstrap (the
  #     pywin32.pth startup import) stay too. Everything else must have
  #     a sibling .pyc before its .py is deleted, or the build fails.
  $pycWhitelist = @(
    'anyio\', 'pydantic\', 'fastapi\',
    'win32\lib\pywintypes.py', 'win32\lib\win32con.py',
    'win32\lib\pywin32_bootstrap.py'
  )
  $pyBefore = @(Get-ChildItem -LiteralPath $site -Recurse -File -Filter '*.py')
  $pyBytesBefore = ($pyBefore | Measure-Object -Sum Length).Sum
  $deletedPy = 0; $deletedPyBytes = 0; $keptPy = 0; $keptPyBytes = 0
  foreach ($f in $pyBefore) {
    $rel = $f.FullName.Substring($site.Length + 1)
    $whitelisted = $false
    foreach ($w in $pycWhitelist) { if ($rel.StartsWith($w)) { $whitelisted = $true; break } }
    if ($whitelisted) { $keptPy++; $keptPyBytes += $f.Length; continue }
    $pyc = [IO.Path]::ChangeExtension($f.FullName, '.pyc')
    if (-not (Test-Path -LiteralPath $pyc)) { throw "pyc-only overreach: $rel has no sibling .pyc" }
    $deletedPy++; $deletedPyBytes += $f.Length
    Remove-Item -LiteralPath $f.FullName -Force
  }
  # __pycache__ .pyc duplicates the legacy .pyc; drop it if a wheel shipped any.
  $cacheBytes = 0
  Get-ChildItem -LiteralPath $site -Recurse -Directory -Force |
    Where-Object { $_.Name -eq '__pycache__' } |
    ForEach-Object {
      $sum = (Get-ChildItem -LiteralPath $_.FullName -Recurse -File -Force |
        Measure-Object -Sum Length).Sum
      if ($null -ne $sum) { $cacheBytes += $sum }
      Remove-Item -LiteralPath $_.FullName -Recurse -Force
    }
  Write-Host ("pyc-only site-packages: {0} .py before ({1:N0} bytes), deleted {2} ({3:N0} bytes saved unpacked), whitelist kept {4} ({5:N0} bytes), __pycache__ dropped {6:N0} bytes" -f `
    $pyBefore.Count, $pyBytesBefore, $deletedPy, $deletedPyBytes, $keptPy, $keptPyBytes, $cacheBytes)
  # Guard: no .py outside the whitelist, whitelist really stayed, and
  # representative sourceless modules really are .pyc-only.
  foreach ($f in @(Get-ChildItem -LiteralPath $site -Recurse -File -Filter '*.py')) {
    $rel = $f.FullName.Substring($site.Length + 1)
    $whitelisted = $false
    foreach ($w in $pycWhitelist) { if ($rel.StartsWith($w)) { $whitelisted = $true; break } }
    if (-not $whitelisted) { throw "pyc-only prune failed: $rel still in payload" }
  }
  foreach ($keep in @('anyio\__init__.py', 'pydantic\__init__.py', 'fastapi\__init__.py',
                      'win32\lib\pywintypes.py', 'win32\lib\win32con.py',
                      'win32\lib\pywin32_bootstrap.py',
                      'typing_extensions.pyc', 'mcp\__init__.pyc')) {
    if (-not (Test-Path -LiteralPath (Join-Path $site $keep))) { throw "pyc-only overreach: $keep missing from payload" }
  }
  $slimNote = 'pyc-only site-packages (whitelist: anyio, pydantic, fastapi, win32/lib keepers); stdlib zip pruned (explicit list in build_hub_payload.ps1 step 5c)'

  # 5c. Fourth cut: python312.zip stdlib trimming, item by item per the
  #     #645 verification method B. Candidates only from the unloaded
  #     set: step 6 prints a sys.modules snapshot of stdlib modules the
  #     import check + top-level sweep actually load, and the evidence
  #     for every entry below is zero imports in the shipped repo code
  #     (fleet-kit/app, fleet-kit/*.py, octopus) and in every locked
  #     wheel (grepped 2026-12-31), plus stdlib-internal references
  #     checked in the CPython 3.12 sources (only lazy dead paths, noted
  #     per group). Each item/group is its own commit; step 6 reverse-
  #     asserts every pruned top-level module is unimportable
  #     (find_spec is None) while the sweep + hub_smoke stay green.
  #     Forbidden zone, never pruned: encodings/, collections/,
  #     importlib/, os/site/codecs/io/abc and the other startup modules
  #     (guarded below). Kept on evidence: smtplib (app/wake_notify.py
  #     imports it), email (cryptography/fastapi/httpx/starlette/
  #     uvicorn import it), ftplib (urllib.request lazy-imports it for
  #     ftp:// URLs), pdb/bdb (click/testing imports pdb).
  #     Runs after step 5 compileall, so build-time tools stay usable
  #     during the build itself. The embeddable zip download above is
  #     still SHA-pinned untouched; only the extracted python312.zip
  #     is repacked. Rollback: revert the single commit per item.
  $stdlibPrune = @(
    # lib2to3: 2to3 refactoring tool, zero imports anywhere shipped.
    'lib2to3/',
    # pydoc + pydoc_data: interactive help only; the one stdlib
    # reference is _sitebuiltins.help() lazy-importing pydoc, so
    # help() in a REPL is the only casualty (Hub is not interactive).
    'pydoc.pyc', 'pydoc_data/',
    # unittest + doctest: test frameworks; the only wheel importers
    # of unittest are jsonschema/certifi tests (pruned in #643), and
    # stdlib doctest references are _test() blocks / doctest itself.
    'unittest/', 'doctest.pyc',
    # msilib (MSI authoring) + curses (needs _curses, absent on
    # Windows): zero imports anywhere shipped.
    'msilib/', 'curses/',
    # xmlrpc + wsgiref: zero imports shipped; the one stdlib
    # reference is multiprocessing.connection XmlListener/XmlClient
    # lazy-importing xmlrpc.client (unused listener type).
    'xmlrpc/', 'wsgiref/',
    # mailbox/imaplib/poplib/nntplib/telnetlib: mail/news/telnet
    # clients, zero imports shipped. smtplib stays (wake_notify).
    'mailbox.pyc', 'imaplib.pyc', 'poplib.pyc', 'nntplib.pyc',
    'telnetlib.pyc',
    # aifc/sunau/wave/sndhdr/chunk (audio formats) + cgi/cgitb
    # (deprecated CGI): zero imports shipped; aifc/wave are only
    # referenced by sndhdr, pruned in the same group.
    'aifc.pyc', 'sunau.pyc', 'wave.pyc', 'sndhdr.pyc', 'chunk.pyc',
    'cgi.pyc', 'cgitb.pyc',
    # profile/cProfile/pstats/trace/tabnanny/modulefinder:
    # profiling and dev tools, zero imports shipped; pstats is only
    # referenced by profile/cProfile, pruned in the same group.
    'profile.pyc', 'cProfile.pyc', 'pstats.pyc', 'trace.pyc',
    'tabnanny.pyc', 'modulefinder.pyc',
    # dbm + shelve (dbm only referenced by shelve) and the toy
    # modules antigravity/this/__hello__/__phello__: zero imports.
    'dbm/', 'shelve.pyc', 'antigravity.pyc', 'this.pyc',
    '__hello__.pyc', '__phello__/'
  )
  $repackPy = Join-Path $tmp 'repack_stdlib_zip.py'
  Set-Content -LiteralPath $repackPy -Encoding ascii -Value @'
import os, sys, zipfile
zip_path, prune_csv = sys.argv[1], sys.argv[2]
prune = [p for p in prune_csv.split(',') if p]
# Forbidden zone: startup modules are never pruned (method B step 3).
forbidden = ('encodings/', 'collections/', 'importlib/', 'os.pyc',
             'site.pyc', 'codecs.pyc', 'io.pyc', 'abc.pyc',
             '_collections_abc.pyc', '_sitebuiltins.pyc')
for entry in prune:
    assert not entry.startswith(forbidden), entry
def pruned_by(name):
    for entry in prune:
        if entry.endswith('/'):
            if name.startswith(entry):
                return entry
        elif name == entry:
            return entry
    return None
src = zipfile.ZipFile(zip_path)
removed = {entry: [0, 0, 0] for entry in prune}  # files, unpacked, compressed
kept = []
for info in src.infolist():
    entry = pruned_by(info.filename)
    if entry is None:
        kept.append(info)
    else:
        r = removed[entry]
        r[0] += 1; r[1] += info.file_size; r[2] += info.compress_size
for entry, r in removed.items():
    assert r[0] > 0, 'stale prune entry matches nothing: ' + entry
    print('stdlib zip pruned %s: %d files, %d bytes unpacked, %d compressed'
          % (entry, r[0], r[1], r[2]))
before = os.path.getsize(zip_path)
tmp_path = zip_path + '.tmp'
with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as dst:
    for info in kept:
        data = src.read(info.filename)
        out = zipfile.ZipInfo(info.filename, info.date_time)
        out.compress_type = zipfile.ZIP_DEFLATED
        out.external_attr = info.external_attr
        dst.writestr(out, data)
src.close()
os.replace(tmp_path, zip_path)
after = os.path.getsize(zip_path)
# Guard: pruned really gone, forbidden-zone keepers really stayed.
names = set(zipfile.ZipFile(zip_path).namelist())
for name in names:
    assert pruned_by(name) is None, 'prune failed, still in zip: ' + name
for keep in ('encodings/__init__.pyc', 'collections/abc.pyc',
             'importlib/__init__.pyc', 'os.pyc', 'site.pyc', 'codecs.pyc',
             'smtplib.pyc', 'ftplib.pyc', 'email/__init__.pyc'):
    assert keep in names, 'prune overreach, keeper missing: ' + keep
print('stdlib zip repacked: %d -> %d bytes (saved %d), %d entries kept'
      % (before, after, before - after, len(names)))
'@
  Invoke-Checked 'repack stdlib zip (prune list above)' {
    & $pyexe -B $repackPy (Join-Path $py "python$tag.zip") ($stdlibPrune -join ',')
  }

  # 6. The runtime must import the whole Hub on its own: no host Python on
  #    PATH, a bogus PYTHONPATH, and every sys.path entry inside the payload.
  #    Per the #645 verification method this also sweeps every top-level
  #    package/module in site-packages (pyc-only included) and checks a
  #    traceback from a sourceless module still carries file + line.
  $importCheckPy = Join-Path $tmp 'import_check.py'
  $prunedTops = @($stdlibPrune | ForEach-Object { ($_ -replace '/$', '') -replace '\.pyc$', '' })
  $importCheckSrc = @'
import importlib, importlib.util, os, sys, traceback
# The script's own dir (build temp) is not part of the payload.
sys.path = [p for p in sys.path
            if os.path.abspath(p) != os.path.dirname(os.path.abspath(__file__))]
import ssl, sqlite3, ctypes  # noqa: F401  (stdlib zip surface)
import smtplib, ftplib, email  # noqa: F401  (kept on evidence, step 5c)
import fastapi, uvicorn, pydantic, starlette, httpx, cryptography  # noqa: F401
import win32api, win32con, win32job, pywintypes  # noqa: F401
import app.main, octopus.fleet, mcp_server  # noqa: F401
hub = os.path.dirname(os.path.dirname(sys.executable)).lower()
outside = [p for p in sys.path if not os.path.abspath(p).lower().startswith(hub)]
assert not outside, outside
site = os.path.join(os.path.dirname(sys.executable), 'Lib', 'site-packages')
names = set()
for entry in sorted(os.listdir(site)):
    path = os.path.join(site, entry)
    if os.path.isdir(path):
        if entry.endswith(('.dist-info', '.data')) or entry in ('__pycache__', 'bin', 'win32'):
            continue  # win32\ is a .pth path dir, covered by win32api et al. above
        for _root, _dirs, files in os.walk(path):
            if any(f.endswith(('.pyc', '.pyd')) for f in files):
                names.add(entry)
                break
    elif entry.endswith(('.pyc', '.pyd')):
        names.add(entry.split('.')[0])
fails = []
for name in sorted(names):
    try:
        importlib.import_module(name)
    except Exception as exc:  # report every broken package, not just the first
        fails.append((name, repr(exc)))
print('top-level import sweep:', len(names), 'packages/modules, fails:', fails)
assert not fails, fails
# Traceback from a pyc-only module: file + line must survive (source
# line text may be absent by design); it must not crash formatting.
try:
    import jsonschema
    jsonschema.validate(1, {'type': 'string'})
except Exception:
    tb = traceback.format_exc()
    print('pyc-only traceback sample:\n' + tb)
    assert 'jsonschema' in tb and 'line' in tb, tb
else:
    raise AssertionError('jsonschema.validate should have raised')
# Reverse assertions (method B step 2): every pruned stdlib top-level
# module must be unimportable from the repacked zip.
for name in '__PRUNED_TOPS__'.split(','):
    if name:
        spec = importlib.util.find_spec(name)
        # __hello__ is a frozen module in CPython 3.12: it stays
        # importable from the interpreter itself even with the zip
        # entry gone, which is fine (zero payload bytes).
        assert spec is None or spec.origin in ('frozen', 'built-in'), \
            'still importable from payload: ' + name
print('stdlib zip pruned tops unimportable:', '__PRUNED_TOPS__')
# Loaded-stdlib snapshot (method B step 1): what the import check +
# sweep actually loaded from python312.zip; future prune candidates
# may only come from outside this set.
loaded = sorted({m.__name__.split('.')[0] for m in list(sys.modules.values())
                 if getattr(m, '__file__', None) and '.zip' in m.__file__})
print('stdlib tops loaded from zip (%d): %s' % (len(loaded), ','.join(loaded)))
print('embedded Hub + MCP facade imports OK on', sys.version.split()[0])
'@
  Set-Content -LiteralPath $importCheckPy -Encoding ascii `
    -Value ($importCheckSrc.Replace('__PRUNED_TOPS__', ($prunedTops -join ',')))
  $savedPath = $env:PATH
  try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $env:PYTHONPATH = 'C:\does-not-exist'
    Push-Location $tmp
    Invoke-Checked 'import check' { & $pyexe -B $importCheckPy }
  } finally {
    Pop-Location
    $env:PATH = $savedPath
    Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
  }

  # 6b. Tunnel client (cloudflared), verified before it ships.
  $cfUrl = "https://github.com/cloudflare/cloudflared/releases/download/$CloudflaredVersion/cloudflared-windows-amd64.exe"
  $cfExe = Join-Path $OutDir 'cloudflared.exe'
  Write-Host "Downloading $cfUrl"
  Invoke-WebRequest -Uri $cfUrl -OutFile $cfExe -UseBasicParsing
  $cfActual = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfExe).Hash.ToLowerInvariant()
  if ($cfActual -ne $CloudflaredSha256.ToLowerInvariant()) {
    throw "SHA-256 mismatch for cloudflared.exe: expected $CloudflaredSha256, got $cfActual"
  }

  # 7. Manifest.
  $listPy = Join-Path $tmp 'list_dists.py'
  Set-Content -LiteralPath $listPy -Encoding ascii -Value @'
import importlib.metadata as md, json
print(json.dumps(sorted(f"{d.metadata['Name']}=={d.version}" for d in md.distributions())))
'@
  $dists = (& $pyexe -B $listPy) | ConvertFrom-Json
  $commit = $env:GITHUB_SHA
  if (-not $commit) { try { $commit = (git -C $RepoRoot rev-parse HEAD) } catch { $commit = 'unknown' } }
  $files = Get-ChildItem -LiteralPath $OutDir -Recurse -File
  $bytes = ($files | Measure-Object -Sum Length).Sum
  $manifest = [ordered]@{
    python          = $PythonVersion
    cloudflared     = $CloudflaredVersion
    cloudflared_sha256 = $CloudflaredSha256
    python_sha256   = $PythonSha256
    packages        = @($dists)
    # Test tools, kept out by the prod/dev split (G4), not by filtering.
    excluded        = @('pytest', 'pytest-cov')
    slim            = $slimNote
    source_commit   = "$commit"
    files           = $files.Count
    unpacked_bytes  = $bytes
  }
  $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $OutDir 'payload.json') -Encoding utf8
  Write-Host ("Hub payload: {0} files, {1:N1} MB unpacked" -f $files.Count, ($bytes / 1MB))
  Write-Host "Packages: $($dists -join ', ')"
} finally {
  Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
