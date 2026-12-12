# Builds the "Sony a6700 Webcam" virtual camera DLLs from Softcam (MIT, https://github.com/tshino/softcam).
# Renames the camera, gives it its own CLSID and shared-memory names (so it never clashes with a stock Softcam),
# builds 64-bit and 32-bit Release DLLs, and copies them to a6700_webcam\bin\x64 and a6700_webcam\bin\x86.
# Needs git and Visual Studio 2022 with "Desktop development with C++". Only maintainers run this; users get the DLLs.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $here "softcam-src"
$tag = "v1.8.1"
$name = "Sony a6700 Webcam"
# {6A700CA4-1B2E-4F3D-9E5A-7C0A6700BEEF}
$guid = "0x6a700ca4, 0x1b2e, 0x4f3d, 0x9e, 0x5a, 0x7c, 0x0a, 0x67, 0x00, 0xbe, 0xef"

if (-not (Test-Path $src)) {
    git clone --quiet --depth 1 --branch $tag https://github.com/tshino/softcam.git $src
}
Push-Location $src
git checkout --quiet -- .   # start from pristine sources so the patch is applied exactly once

function Edit-File($path, $pairs) {
    $path = Join-Path $src $path
    $t = [IO.File]::ReadAllText($path)
    foreach ($p in $pairs) {
        if (-not $t.Contains($p[0])) { throw "patch target not found in ${path}: $($p[0])" }
        $t = $t.Replace($p[0], $p[1])
    }
    [IO.File]::WriteAllText($path, $t, (New-Object Text.UTF8Encoding $false))
}

Edit-File "src\softcam\softcam.cpp" @(
    , @("0xaef3b972, 0x5fa5, 0x4647, 0x95, 0x71, 0x35, 0x8e, 0xb4, 0x72, 0xbc, 0x9e", $guid)
    , @('L"DirectShow Softcam"', "L`"$name`"")
)
Edit-File "src\softcamcore\DShowSoftcam.cpp" @(
    , @('NAME("DirectShow Softcam")', "NAME(`"$name`")")
    , @('L"DirectShow Softcam Stream"', "L`"$name Stream`"")
)
Edit-File "src\softcamcore\FrameBuffer.cpp" @(
    , @('"DirectShow Softcam/NamedMutex"', '"A6700Webcam/NamedMutex"')
    , @('"DirectShow Softcam/SharedMemory"', '"A6700Webcam/SharedMemory"')
)

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = if (Test-Path $vswhere) { & $vswhere -latest -requires Microsoft.Component.MSBuild -property installationPath } else { "C:\Program Files\Microsoft Visual Studio\2022\Community" }
$msbuild = Join-Path $vs "MSBuild\Current\Bin\MSBuild.exe"

$bin = Join-Path (Split-Path $here) "a6700_webcam\bin"
foreach ($pf in @(@("x64", "x64"), @("Win32", "x86"))) {
    & $msbuild "softcam.sln" /t:softcam /p:Configuration=Release /p:Platform=$($pf[0]) /m /nologo /v:minimal
    if ($LASTEXITCODE -ne 0) { throw "build failed for $($pf[0])" }
    $dll = Get-ChildItem -Recurse -Filter softcam.dll | Where-Object { $_.FullName -match "\\$($pf[0])\\Release\\|dist\\bin\\$($pf[0])\\" } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $dll) { throw "softcam.dll for $($pf[0]) not found" }
    New-Item -ItemType Directory -Force (Join-Path $bin $pf[1]) | Out-Null
    Copy-Item $dll.FullName (Join-Path $bin "$($pf[1])\a6700_webcam_cam.dll") -Force
}
Copy-Item LICENSE (Join-Path $bin "SOFTCAM_LICENSE.txt") -Force
git checkout --quiet -- .
Pop-Location
Write-Output "OK: $bin"
