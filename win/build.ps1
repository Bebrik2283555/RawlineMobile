#requires -Version 5.1
<#
.SYNOPSIS
    Собирает debug-APK RawlineMobile на нативном Windows: без WSL, без bash.

.DESCRIPTION
    Повторяет шаги .github/actions/android-build и .github/actions/rawline-core:
      1) нативные транспорты (scripts/stage_native_transports.py)
      2) RawlineCore.aar + схема sing-box из ttrroyy/Rawline
      3) снапшоты routeprofiles и sing-box dashboard
      4) qWDTT (с VK Teams), olcRTC, CSQTT и FreeTurn для выбранных ABI
      5) .\gradlew.bat app:assembleOssDebug

    Пути берутся из окружения: ANDROID_HOME (или ANDROID_SDK_ROOT), ANDROID_NDK_HOME
    (по умолчанию <SDK>\ndk\28.2.13676358), JAVA_HOME. В файлах проекта пути не
    прописываются.

.PARAMETER Abi
    ABI для APK. По умолчанию только arm64-v8a. Ядро всё равно собирается для всех
    трёх ABI, как в CI.

.PARAMETER SkipTransports
    Не перекачивать нативные транспорты (deployment\carriers уже заполнен).

.PARAMETER SkipCore
    Не пересобирать app\libs\RawlineCore.aar и схему (использовать готовые).

.PARAMETER SkipCarriers
    Не собирать qWDTT и FreeTurn.

.PARAMETER SkipAssets
    Не обновлять routeprofiles и sb-dashboard.

.PARAMETER SkipGradle
    Остановиться после подготовки артефактов.

.EXAMPLE
    .\build.ps1

.EXAMPLE
    .\build.ps1 -Abi arm64-v8a,armeabi-v7a,x86_64

.EXAMPLE
    .\build.ps1 -SkipCore -SkipAssets
#>
[CmdletBinding()]
param(
    [ValidateSet('arm64-v8a', 'armeabi-v7a', 'x86_64')]
    [string[]]$Abi = @('arm64-v8a'),
    [string]$OlcrtcSrc = 'C:\3x-ui fork\olcrtc\olcrtc-ghostlane',
    [string]$CsqttSrc = 'C:\3x-ui fork\csqtt\csqtt-main',
    [string]$QwdttTeamsSrc = 'C:\3x-ui fork\qwdtt\proxy-turn-vk-android-master(latest)\go_client',
    [switch]$SkipTransports,
    [switch]$SkipCore,
    [switch]$SkipCarriers,
    [switch]$SkipAssets,
    [switch]$SkipGradle
)

$ErrorActionPreference = 'Stop'

if (Test-Path 'A:\cache_compils') {
    if (-not $env:GOCACHE) { $env:GOCACHE = 'A:\cache_compils\go\build' }
    if (-not $env:GOMODCACHE) { $env:GOMODCACHE = 'A:\cache_compils\go\mod' }
    if (-not $env:CARGO_HOME) { $env:CARGO_HOME = 'A:\cache_compils\cargo' }
    if (-not $env:RUSTUP_HOME) { $env:RUSTUP_HOME = 'A:\cache_compils\rustup' }
    if (-not $env:GRADLE_USER_HOME) { $env:GRADLE_USER_HOME = 'A:\cache_compils\gradle' }
}

# gomobile падает с паникой на скрытых переменных окружения Windows вроде '=C:' (cmd.exe per-drive cwd).
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class Win32Env {
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Auto)]
    public static extern bool SetEnvironmentVariable(string lpName, string lpValue);
    public static void ClearDriveEnv() {
        for (char c = 'A'; c <= 'Z'; c++) {
            SetEnvironmentVariable("=" + c + ":", null);
        }
        SetEnvironmentVariable("=::", null);
        SetEnvironmentVariable("=ExitCode", null);
    }
}
'@ -Language CSharp
[Win32Env]::ClearDriveEnv()

$root = Split-Path -Parent $PSScriptRoot
$ndkVersion = '28.2.13676358'
# Those must stay in sync with the TAGS/TARGET of script/build_android.sh in ttrroyy/Rawline.
$coreTags = 'with_gvisor,with_quic,with_wireguard,with_utls,with_clash_api,with_openvpn,with_openconnect,with_naive_outbound,badlinkname,tfogo_checklinkname0'
$coreTargets = 'android/arm64,android/arm,android/amd64'
$androidApi = 24

function Assert-Exit([string]$what) {
    if ($LASTEXITCODE -ne 0) { throw "$what завершился с кодом $LASTEXITCODE" }
}

function Get-Property([string]$name) {
    $line = Get-Content (Join-Path $root 'nb4a.properties') |
        Where-Object { $_ -match "^$name=" } | Select-Object -First 1
    if (-not $line) { throw "в nb4a.properties нет $name" }
    return ($line -replace "^$name=", '').Trim()
}

function Get-PinnedSource([string]$url, [string]$ref, [string]$dir) {
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
    New-Item -ItemType Directory $dir | Out-Null
    & git init -q $dir; Assert-Exit 'git init'
    & git -C $dir remote add origin $url; Assert-Exit 'git remote add'
    & git -C $dir fetch -q --depth 1 origin $ref; Assert-Exit 'git fetch'
    & git -C $dir checkout -q --detach FETCH_HEAD; Assert-Exit 'git checkout'
    $head = (& git -C $dir rev-parse HEAD | Out-String).Trim()
    if ($head -ne $ref) { throw "${url}: ожидался коммит $ref, получен $head" }
}

function Get-Tarball([string]$url, [string]$dest) {
    $tmp = Join-Path $env:TEMP ('rawline-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory $tmp | Out-Null
    try {
        $archive = Join-Path $tmp 'snapshot.tar.gz'
        & curl.exe -fsSL --retry 3 -o $archive $url; Assert-Exit "curl $url"
        $extract = Join-Path $tmp 'unpacked'
        New-Item -ItemType Directory $extract | Out-Null
        & tar.exe -xzf $archive -C $extract; Assert-Exit "tar $url"
        $top = Get-ChildItem $extract -Directory | Select-Object -First 1
        if (-not $top) { throw "архив пуст: $url" }
        if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
        New-Item -ItemType Directory -Force $dest | Out-Null
        Get-ChildItem $top.FullName -Force | Copy-Item -Destination $dest -Recurse -Force
    } finally {
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    }
}

function Get-CarrierToolchain([string]$abi) {
    switch ($abi) {
        'arm64-v8a' { return @{ Arch = 'arm64'; Clang = 'aarch64-linux-android24-clang.cmd'; GoArm = $null } }
        'armeabi-v7a' { return @{ Arch = 'arm'; Clang = 'armv7a-linux-androideabi24-clang.cmd'; GoArm = '7' } }
        'x86_64' { return @{ Arch = 'amd64'; Clang = 'x86_64-linux-android24-clang.cmd'; GoArm = $null } }
    }
}

# ---------------------------------------------------------------- environment

foreach ($tool in 'git', 'go', 'curl.exe', 'tar.exe') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "не найден $tool в PATH" }
}
$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { $python = (Get-Command py -ErrorAction SilentlyContinue) }
if (-not $python) { throw 'не найден Python 3 (python или py) в PATH' }
$python = $python.Source

$sdk = $env:ANDROID_HOME
if (-not $sdk) { $sdk = $env:ANDROID_SDK_ROOT }
if (-not $sdk -and (Test-Path "$env:LOCALAPPDATA\Android\Sdk")) {
    $sdk = "$env:LOCALAPPDATA\Android\Sdk"
}
if (-not $sdk -or -not (Test-Path $sdk)) {
    throw 'задай ANDROID_HOME (или ANDROID_SDK_ROOT) - путь к Android SDK'
}
$sdk = (Resolve-Path $sdk).Path

$ndk = $env:ANDROID_NDK_HOME
if (-not $ndk) { $ndk = Join-Path $sdk "ndk\$ndkVersion" }
if (-not (Test-Path $ndk)) {
    $sdkmanager = Join-Path $sdk 'cmdline-tools\latest\bin\sdkmanager.bat'
    if (-not (Test-Path $sdkmanager)) {
        throw "нет NDK $ndkVersion. Поставь его: sdkmanager --install 'ndk;$ndkVersion'"
    }
    Write-Host "Ставлю NDK $ndkVersion (это надолго)..." -ForegroundColor Yellow
    'y' | & $sdkmanager --install "ndk;$ndkVersion"; Assert-Exit 'sdkmanager'
}
if (-not (Test-Path $ndk)) { throw "NDK так и не появился: $ndk" }
$ndk = (Resolve-Path $ndk).Path
if ($ndk -match '\s') {
    throw "путь к NDK содержит пробелы ($ndk): gomobile подставляет CC без кавычек. Перенеси SDK в путь без пробелов."
}
$env:ANDROID_HOME = $sdk
$env:ANDROID_NDK_HOME = $ndk
$ndkBin = Join-Path $ndk 'toolchains\llvm\prebuilt\windows-x86_64\bin'
if (-not (Test-Path $ndkBin)) { throw "в NDK нет windows-x86_64 тулчейна: $ndkBin" }

if (-not $env:JAVA_HOME -or -not (Test-Path $env:JAVA_HOME)) { throw 'задай JAVA_HOME - путь к JDK 17' }
$env:PATH = "$env:JAVA_HOME\bin;$env:PATH"

$goBin = (& go env GOPATH | Out-String).Trim() + '\bin'
$env:PATH = "$goBin;$env:PATH"
if (-not $env:PATHEXT) { $env:PATHEXT = '.COM;.EXE;.BAT;.CMD' }
elseif ($env:PATHEXT -notmatch '(?i)\.CMD') { $env:PATHEXT = "$env:PATHEXT;.CMD" }

# gomobile проверяет os.Stat на имени без расширения, а в NDK лежит только .cmd.
# Go сам находит .cmd по PATHEXT и запускает его через cmd.exe, так что пустышки
# без расширения нужны только для этой проверки.
foreach ($prefix in 'aarch64-linux-android24', 'armv7a-linux-androideabi24', 'x86_64-linux-android24') {
    foreach ($suffix in 'clang', 'clang++') {
        $cmd = Join-Path $ndkBin "$prefix-$suffix.cmd"
        $bare = Join-Path $ndkBin "$prefix-$suffix"
        if ((Test-Path $cmd) -and -not (Test-Path $bare)) { Copy-Item $cmd $bare }
    }
}

foreach ($tool in 'gomobile', 'gobind') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Host "Ставлю $tool v0.1.13..." -ForegroundColor Yellow
        & go install "github.com/sagernet/gomobile/cmd/$tool@v0.1.13"; Assert-Exit "go install $tool"
    }
}

Write-Host "SDK: $sdk"
Write-Host "NDK: $ndk"
Write-Host "ABI: $($Abi -join ', ')"

# ------------------------------------------------------------------ transports

if (-not $SkipTransports) {
    Write-Host '== Нативные транспорты' -ForegroundColor Cyan
    & $python (Join-Path $root 'scripts\stage_native_transports.py'); Assert-Exit 'stage_native_transports.py'
}

# ------------------------------------------------------------------------ core

if ($SkipCore -and -not (Test-Path (Join-Path $root 'app\libs\RawlineCore.aar'))) {
    throw 'нет app\libs\RawlineCore.aar: запусти без -SkipCore'
}

if (-not $SkipCore) {
    Write-Host '== RawlineCore.aar и схема sing-box' -ForegroundColor Cyan

    $ref = Get-Property 'THRONE_AAR_REF'
    $coreDir = Join-Path $env:TEMP 'rawline-core-src'
    Get-PinnedSource 'https://github.com/ttrroyy/Rawline.git' $ref $coreDir

    $autoSelectPatch = Join-Path $root 'core-patches\auto-selection-and-system-tun.patch'
    if (Test-Path $autoSelectPatch) {
        & git -C $coreDir apply --whitespace=error $autoSelectPatch; Assert-Exit 'auto-selection-and-system-tun.patch'
    }

    foreach ($patch in 'prepare_mobile_core.py', 'patch_mobile_trusttunnel.py', 'patch_mobile_socks.py',
        'patch_mobile_xray_socks.py', 'patch_mobile_obfs.py', 'patch_mobile_warp.py') {
        & $python (Join-Path $root "scripts\$patch") (Join-Path $coreDir 'core'); Assert-Exit $patch
    }

    Push-Location (Join-Path $coreDir 'core')
    try {
        & $python (Join-Path $coreDir 'script\reality_overlay.py') --in-place; Assert-Exit 'reality_overlay.py'

        $singBoxVersion = (& go list -m -f '{{.Version}}' github.com/sagernet/sing-box | Out-String).Trim()
        if (-not $singBoxVersion) { throw 'не удалось определить версию sing-box' }
        $ldflags = "-s -w -checklinkname=0 -X github.com/sagernet/sing-box/constant.Version=$singBoxVersion -X runtime.godebugDefault=multipathtcp=0"

        $aar = Join-Path $root 'app\libs\RawlineCore.aar'
        New-Item -ItemType Directory -Force (Split-Path -Parent $aar) | Out-Null
        if (-not $env:CGO_LDFLAGS_ALLOW) { $env:CGO_LDFLAGS_ALLOW = '.*' }
        Write-Host 'gomobile bind (несколько минут)...' -ForegroundColor Yellow
        & gomobile bind -v -o $aar -target $coreTargets -androidapi $androidApi `
            -javapkg app.rawline.core -libname rawline -trimpath -ldflags $ldflags -tags $coreTags ./mobile
        Assert-Exit 'gomobile bind'

        $schema = Join-Path $root 'app\src\main\assets\schema\sing-box.json'
        New-Item -ItemType Directory -Force (Split-Path -Parent $schema) | Out-Null
        $env:CGO_ENABLED = '0'
        & go run -trimpath '-ldflags=-checklinkname=0' -tags "$coreTags,with_purego" ./cmd/schemagen -o $schema
        Assert-Exit 'schemagen'
        $env:CGO_ENABLED = '1'
    } finally {
        Pop-Location
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead($aar)
    try { $aarNames = $zip.Entries | ForEach-Object { $_.FullName } } finally { $zip.Dispose() }
    foreach ($a in 'arm64-v8a', 'armeabi-v7a', 'x86_64') {
        if ($aarNames -notcontains "jni/$a/librawline.so") { throw "в RawlineCore.aar нет jni/$a/librawline.so" }
    }
    if (-not (Test-Path $schema)) { throw 'схема sing-box.json не создана' }
}

# ---------------------------------------------------------------------- assets

if (-not $SkipAssets) {
    Write-Host '== routeprofiles и sing-box dashboard' -ForegroundColor Cyan

    $rp = Join-Path $root 'app\src\main\assets\routeprofiles'
    if (Test-Path $rp) { Remove-Item -Recurse -Force $rp }
    New-Item -ItemType Directory -Force (Join-Path $rp 'profile') | Out-Null
    & curl.exe -fsSL --retry 3 -o (Join-Path $rp 'srslist.h') 'https://raw.githubusercontent.com/throneproj/routeprofiles/rule-set/srslist.h'
    Assert-Exit 'curl srslist.h'
    if (-not (Get-Item (Join-Path $rp 'srslist.h')).Length) { throw 'srslist.h пустой' }
    Get-Tarball 'https://codeload.github.com/throneproj/routeprofiles/tar.gz/refs/heads/profile' (Join-Path $rp 'profile')

    $sb = Join-Path $root 'app\src\main\assets\sb-dashboard'
    Get-Tarball 'https://codeload.github.com/SagerNet/sing-box-dashboard/tar.gz/refs/heads/gh-pages' $sb
    Get-ChildItem $sb -Recurse -Force -File | Where-Object { $_.Name.StartsWith('.') } | Remove-Item -Force
    $underscore = Get-ChildItem $sb -Recurse -Force -Directory | Where-Object { $_.Name.StartsWith('_') }
    if ($underscore) { throw "в дашборде есть каталоги с _: $($underscore.FullName -join ', ')" }
    if (-not (Test-Path (Join-Path $sb 'index.html'))) { throw 'в дашборде нет index.html' }
    & $python (Join-Path $root 'buildScript\dashboard_css.py') $sb; Assert-Exit 'dashboard_css.py'
}

# -------------------------------------------------------------------- carriers

if (-not $SkipCarriers) {
    Write-Host '== qWDTT 1.5.1' -ForegroundColor Cyan
    $qwdttRef = Get-Property 'THRONE_QWDTT_REF'
    $src = Join-Path $env:TEMP ('qwdtt151-' + [guid]::NewGuid().ToString('N'))
    Get-PinnedSource 'https://github.com/ttrroyy/Rawline.git' $qwdttRef $src
    & $python (Join-Path $root 'scripts\prepare_qwdtt145.py') (Join-Path $src 'qwdtt'); Assert-Exit 'prepare_qwdtt145.py'
    & $python (Join-Path $root 'scripts\prepare_android_qwdtt.py') (Join-Path $src 'qwdtt'); Assert-Exit 'prepare_android_qwdtt.py'
    & $python (Join-Path $root 'scripts\prepare_csqtt_compat_bridge.py') (Join-Path $src 'qwdtt'); Assert-Exit 'prepare_csqtt_compat_bridge.py'
    if ($QwdttTeamsSrc -and (Test-Path $QwdttTeamsSrc)) {
        & $python (Join-Path $root 'scripts\prepare_qwdtt151.py') (Join-Path $src 'qwdtt') $QwdttTeamsSrc; Assert-Exit 'prepare_qwdtt151.py'
    }

    Push-Location (Join-Path $src 'qwdtt')
    try {
        & gofmt -w .; Assert-Exit 'gofmt'
        $env:GOOS = 'windows'; $env:GOARCH = 'amd64'; $env:CGO_ENABLED = '0'
        & go test -run 'TestMobileSOCKS|TestPrivateBridgeConfig|TestCSQTT|TestBridgeConfigAndCSQTT|TestTurnAccountServer|TestMintTeams|TestTeams|TestObfs|TestReplay|TestUnified|TestAccountWorker|TestVkAnonDisabled|TestTURN|TestRAWDisconnect' -skip 'TestTeamsDiskCacheSurvivesRestartAndDrop' -count=1 .; Assert-Exit 'qwdtt go test'

        foreach ($targetAbi in $Abi) {
            $tc = Get-CarrierToolchain $targetAbi
            $out = Join-Path $root "deployment\qwdtt151\$targetAbi"
            New-Item -ItemType Directory -Force $out | Out-Null

            $env:GOOS = 'android'; $env:GOARCH = $tc.Arch; $env:CGO_ENABLED = '1'
            $env:CC = Join-Path $ndkBin $tc.Clang
            if ($tc.GoArm) { $env:GOARM = $tc.GoArm } else { Remove-Item Env:GOARM -ErrorAction SilentlyContinue }

            & go build -trimpath -buildmode=pie '-ldflags=-s -w -checklinkname=0' -o (Join-Path $out 'libqwdtt.so') .
            Assert-Exit "qwdtt $targetAbi"
            $elf = (& (Join-Path $ndkBin 'llvm-readelf.exe') -h (Join-Path $out 'libqwdtt.so') | Out-String)
            if ($elf -notmatch 'DYN') { throw "libqwdtt.so ($targetAbi) не PIE" }

            Set-Content (Join-Path $out 'SOURCES.txt') -Value @("Rawline $qwdttRef", "Android ABI $targetAbi", 'qWDTT upstream 1.5.1 + VK Teams') -Encoding ASCII
            $stage = Join-Path $root "deployment\carriers\$targetAbi"
            New-Item -ItemType Directory -Force $stage | Out-Null
            Copy-Item (Join-Path $out 'libqwdtt.so') $stage -Force
            $lic = Join-Path $root "app\src\main\assets\carrier-licenses\$targetAbi"
            New-Item -ItemType Directory -Force $lic | Out-Null
            Copy-Item (Join-Path $out 'SOURCES.txt') (Join-Path $lic 'qWDTT-1.5.1-SOURCES.txt') -Force
            Write-Host "  qWDTT $targetAbi готов"
        }
    } finally {
        Pop-Location
        Remove-Item -Recurse -Force $src -ErrorAction SilentlyContinue
    }

    if ($OlcrtcSrc -and (Test-Path $OlcrtcSrc)) {
        Write-Host '== olcRTC (local)' -ForegroundColor Cyan
        $olcStage = Join-Path $env:TEMP ('olcrtc-' + [guid]::NewGuid().ToString('N'))
        & robocopy $OlcrtcSrc $olcStage /E /XD .git /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy olcRTC завершился с кодом $LASTEXITCODE" }
        $global:LASTEXITCODE = 0
        try {
            $socksGo = Join-Path $olcStage 'internal\client\socks.go'
            if ((Test-Path $socksGo) -and ((Get-Content $socksGo -Raw) -notmatch 'slices\.Contains\(methods')) {
                & $python (Join-Path $root 'scripts\prepare_mobile_olcrtc.py') $olcStage; Assert-Exit 'prepare_mobile_olcrtc.py'
            }
            $cmdDir = Join-Path $olcStage 'cmd\rawline-olcrtc'
            New-Item -ItemType Directory -Force $cmdDir | Out-Null
            Copy-Item (Join-Path $root 'carriers\olcrtc\*.go') $cmdDir -Force

            Push-Location $olcStage
            try {
                $env:GOOS = 'windows'; $env:GOARCH = 'amd64'; $env:CGO_ENABLED = '0'
                Remove-Item Env:CC -ErrorAction SilentlyContinue
                & go test -count=1 ./cmd/rawline-olcrtc; Assert-Exit 'olcrtc go test'

                foreach ($targetAbi in $Abi) {
                    $tc = Get-CarrierToolchain $targetAbi
                    $out = Join-Path $root "deployment\olcrtc\$targetAbi"
                    New-Item -ItemType Directory -Force $out | Out-Null

                    $env:GOOS = 'android'; $env:GOARCH = $tc.Arch; $env:CGO_ENABLED = '1'
                    $env:CC = Join-Path $ndkBin $tc.Clang
                    if ($tc.GoArm) { $env:GOARM = $tc.GoArm } else { Remove-Item Env:GOARM -ErrorAction SilentlyContinue }

                    & go build -buildvcs=false -trimpath -buildmode=pie `
                        '-ldflags=-s -w -checklinkname=0 -linkmode=external -extldflags=-Wl,-z,max-page-size=16384' `
                        -o (Join-Path $out 'libolcrtc.so') ./cmd/rawline-olcrtc
                    Assert-Exit "olcrtc $targetAbi"
                    $elf = (& (Join-Path $ndkBin 'llvm-readelf.exe') -h (Join-Path $out 'libolcrtc.so') | Out-String)
                    if ($elf -notmatch 'DYN') { throw "libolcrtc.so ($targetAbi) не PIE" }

                    $stage = Join-Path $root "deployment\carriers\$targetAbi"
                    New-Item -ItemType Directory -Force $stage | Out-Null
                    Copy-Item (Join-Path $out 'libolcrtc.so') $stage -Force
                    Write-Host "  olcRTC $targetAbi готов"
                }
            } finally {
                Pop-Location
            }
        } finally {
            Remove-Item -Recurse -Force $olcStage -ErrorAction SilentlyContinue
        }
    }

    if ($CsqttSrc -and (Test-Path (Join-Path $CsqttSrc 'rust-client'))) {
        Write-Host '== CSQTT (local)' -ForegroundColor Cyan
        if (-not (Get-Command 'cargo' -ErrorAction SilentlyContinue)) { throw 'не найден cargo в PATH для сборки CSQTT' }
        $csStage = Join-Path $env:TEMP ('csqtt-' + [guid]::NewGuid().ToString('N'))
        & robocopy $CsqttSrc $csStage /E /XD .git target /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy CSQTT завершился с кодом $LASTEXITCODE" }
        $global:LASTEXITCODE = 0
        try {
            $tunRs = Join-Path $csStage 'rust-client\tun.rs'
            if ((Test-Path $tunRs) -and ((Get-Content $tunRs -Raw) -notmatch 'PeerCredentials')) {
                & $python (Join-Path $root 'scripts\prepare_private_csqtt.py') $csStage; Assert-Exit 'prepare_private_csqtt.py'
            }
            $mainRs = Join-Path $csStage 'rust-client\main.rs'
            if ((Test-Path $mainRs) -and ((Get-Content $mainRs -Raw) -notmatch 'fn mobile_config\(\)')) {
                & $python (Join-Path $root 'scripts\prepare_csqtt_teams_mobile.py') $csStage; Assert-Exit 'prepare_csqtt_teams_mobile.py'
            }
            $cargoTarget = if (Test-Path 'A:\cache_compils\cargo\targets\csqtt-android-teams') {
                'A:\cache_compils\cargo\targets\csqtt-android-teams'
            } elseif (Test-Path 'A:\cache_compils') {
                'A:\cache_compils\csqtt_target'
            } else {
                Join-Path $csStage 'rust-build'
            }
            $env:CARGO_TARGET_DIR = $cargoTarget

            Push-Location (Join-Path $csStage 'rust-client')
            try {
                foreach ($targetAbi in $Abi) {
                    $rustTriple = switch ($targetAbi) {
                        'arm64-v8a' { 'aarch64-linux-android' }
                        'armeabi-v7a' { 'armv7-linux-androideabi' }
                        'x86_64' { 'x86_64-linux-android' }
                    }
                    & cargo ndk -t $targetAbi -P 26 build --release --locked; Assert-Exit "csqtt cargo ndk $targetAbi"
                    $bin = Join-Path $cargoTarget "$rustTriple\release\client"
                    if (-not (Test-Path $bin)) { throw "не найден бинарник CSQTT: $bin" }
                    $elf = (& (Join-Path $ndkBin 'llvm-readelf.exe') -h $bin | Out-String)
                    if ($elf -notmatch 'DYN') { throw "libcsqtt_transport.so ($targetAbi) не PIE" }
                    $stage = Join-Path $root "deployment\carriers\$targetAbi"
                    New-Item -ItemType Directory -Force $stage | Out-Null
                    Copy-Item $bin (Join-Path $stage 'libcsqtt_transport.so') -Force
                    Write-Host "  CSQTT $targetAbi готов"
                }
            } finally {
                Pop-Location
            }
        } finally {
            Remove-Item -Recurse -Force $csStage -ErrorAction SilentlyContinue
        }
    }

    Write-Host '== FreeTurn' -ForegroundColor Cyan
    $freeturnRef = 'ece7da66058b07a11b8c945a1aa80c6368ec27ac'
    $gvisorRef = 'v0.0.0-20260906120324-45bde0d1defa'
    $src = Join-Path $env:TEMP ('freeturn-' + [guid]::NewGuid().ToString('N'))
    Get-PinnedSource 'https://github.com/hackdiaz-dev/free-turn-proxy.git' $freeturnRef $src
    New-Item -ItemType Directory -Force (Join-Path $src 'cmd\rawline') | Out-Null
    Copy-Item (Join-Path $root 'carriers\freeturn\*.go') (Join-Path $src 'cmd\rawline') -Force
    New-Item -ItemType Directory -Force (Join-Path $src 'internal\provider\vk\internal\vkauth') | Out-Null
    Copy-Item (Join-Path $root 'carriers\freeturn\patch\vkauth\*.go') (Join-Path $src 'internal\provider\vk\internal\vkauth') -Force
    Copy-Item (Join-Path $root 'carriers\freeturn\patch\vk\*.go') (Join-Path $src 'internal\provider\vk') -Force

    Push-Location $src
    try {
        & go get "gvisor.dev/gvisor@$gvisorRef"; Assert-Exit 'go get gvisor'
        $env:GOOS = 'windows'; $env:GOARCH = 'amd64'; $env:CGO_ENABLED = '0'
        Remove-Item Env:CC -ErrorAction SilentlyContinue
        & go test -mod=mod -count=1 -timeout 300s ./cmd/rawline ./internal/provider/vk/internal/vkauth; Assert-Exit 'freeturn go test'
    } finally {
        Pop-Location
    }

    Push-Location (Join-Path $src 'cmd\rawline')
    try {

        foreach ($targetAbi in $Abi) {
            $tc = Get-CarrierToolchain $targetAbi
            $out = Join-Path $root "deployment\freeturn\$targetAbi"
            New-Item -ItemType Directory -Force $out | Out-Null

            $env:GOOS = 'android'; $env:GOARCH = $tc.Arch; $env:CGO_ENABLED = '1'
            $env:CC = Join-Path $ndkBin $tc.Clang
            if ($tc.GoArm) { $env:GOARM = $tc.GoArm } else { Remove-Item Env:GOARM -ErrorAction SilentlyContinue }

            & go build -mod=mod -trimpath -buildvcs=false -buildmode=pie `
                '-ldflags=-s -w -checklinkname=0 -linkmode=external -extldflags=-Wl,-z,max-page-size=16384' `
                -o (Join-Path $out 'libfreeturn.so') .
            Assert-Exit "freeturn $targetAbi"
            $elf = (& (Join-Path $ndkBin 'llvm-readelf.exe') -h (Join-Path $out 'libfreeturn.so') | Out-String)
            if ($elf -notmatch 'DYN') { throw "libfreeturn.so ($targetAbi) не PIE" }

            Copy-Item (Join-Path $src 'LICENSE') (Join-Path $out 'FreeTurn-LICENSE') -Force
            $versionName = Get-Property 'VERSION_NAME'
            Set-Content (Join-Path $out 'SOURCES.txt') -Value @("RawlineMobile $versionName", "free-turn-proxy $freeturnRef", "Android ABI $targetAbi") -Encoding ASCII
            Copy-Item (Join-Path $out 'libfreeturn.so') (Join-Path $root "deployment\carriers\$targetAbi") -Force
            $lic = Join-Path $root "app\src\main\assets\carrier-licenses\$targetAbi"
            New-Item -ItemType Directory -Force $lic | Out-Null
            Copy-Item (Join-Path $out 'FreeTurn-LICENSE') $lic -Force
            Copy-Item (Join-Path $out 'SOURCES.txt') (Join-Path $lic 'FreeTurn-SOURCES.txt') -Force
            Write-Host "  FreeTurn $targetAbi готов"
        }
    } finally {
        Pop-Location
        Remove-Item -Recurse -Force $src -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------------- gradle

if ($SkipGradle) {
    Write-Host 'Подготовка артефактов закончена (Gradle пропущен).' -ForegroundColor Green
    return
}

Write-Host '== Gradle' -ForegroundColor Cyan
Push-Location $root
try {
    & .\gradlew.bat app:assembleOssDebug "-PrawlineAbis=$($Abi -join ',')"
    Assert-Exit 'gradlew app:assembleOssDebug'
} finally {
    Pop-Location
}

$apks = Get-ChildItem (Join-Path $root 'app\build\outputs\apk\oss\debug') -Filter *.apk -ErrorAction SilentlyContinue
if (-not $apks) { throw 'APK не найден в app\build\outputs\apk\oss\debug' }
Write-Host ''
Write-Host 'Готово:' -ForegroundColor Green
$apks | ForEach-Object { Write-Host "  $($_.FullName)  ($([math]::Round($_.Length / 1MB, 1)) МБ)" }
Write-Host 'Debug-сборка ставится как app.rawline.mobile.debug и не заменяет установленный Rawline.'
