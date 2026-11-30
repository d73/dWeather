param(
    [Parameter(Mandatory = $true)][ValidatePattern('^\d+\.\d+\.\d+\.\d+$')][string]$Version,
    [string]$SigningThumbprint
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$workspace = Split-Path -Parent $project
$tempRoot = Join-Path $workspace 'Temp'
New-Item -ItemType Directory -Force -Path $tempRoot | Out-Null
$buildRoot = Join-Path $tempRoot ('dweather-tile-' + [guid]::NewGuid().ToString('N'))
$contents = Join-Path $buildRoot 'contents'
New-Item -ItemType Directory -Path $contents -Force | Out-Null
$kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
$makeAppx = Get-ChildItem -Path $kits -Filter 'makeappx.exe' -File -Recurse |
    Where-Object { $_.Directory.Name -eq 'x64' } | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $makeAppx) { throw 'Windows SDK MakeAppx was not found.' }
$signTool = Join-Path $makeAppx.DirectoryName 'signtool.exe'
$csproj = Join-Path $PSScriptRoot 'companion\dWeather.Tile.csproj'
& dotnet publish $csproj -c Release -r win-x64 --self-contained true -o $contents
if ($LASTEXITCODE -ne 0) { throw 'Companion publish failed.' }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'package\Assets') -Destination $contents -Recurse -Force
[xml]$manifest = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'package\AppxManifest.xml')
$identity = $manifest.Package.Identity
$identity.SetAttribute('Version', $Version)
$manifest.Save((Join-Path $contents 'AppxManifest.xml'))
$package = Join-Path $buildRoot 'dWeather.Tile.msix'
& $makeAppx.FullName pack /d $contents /p $package | Out-File -FilePath (Join-Path $buildRoot 'makeappx.log')
if ($LASTEXITCODE -ne 0) { throw 'MSIX packaging failed.' }
if ($SigningThumbprint) {
    if (-not (Test-Path -LiteralPath $signTool -PathType Leaf)) { throw 'Windows SDK SignTool was not found.' }
    & $signTool sign /fd SHA256 /sha1 $SigningThumbprint $package
    if ($LASTEXITCODE -ne 0) { throw 'Package signing failed.' }
}
Write-Output "Package: $package"
