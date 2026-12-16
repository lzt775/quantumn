param(
    [string]$ReleaseTag = '2026-12-14',
    [string]$ArchivePath = (Join-Path $PSScriptRoot "qlib_data\archives\$ReleaseTag\qlib_bin.tar.gz"),
    [string]$TargetDir = (Join-Path $PSScriptRoot "qlib_data\cn_data_$ReleaseTag"),
    [string]$ProxyUrl
)

$ErrorActionPreference = 'Stop'
$archive = [System.IO.Path]::GetFullPath($ArchivePath)
$target = [System.IO.Path]::GetFullPath($TargetDir)
if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
    throw "未找到数据包：$archive。请先从 GitHub Release 下载 qlib_bin.tar.gz。"
}
if ((Test-Path (Join-Path $target 'calendars')) -or (Test-Path (Join-Path $target 'features'))) {
    throw "目标目录已有 Qlib 数据，请先选择其他 -TargetDir：$target"
}

$webOptions = @{}
if ($ProxyUrl) {
    $webOptions.Proxy = $ProxyUrl
}
$manifestUrl = "https://github.com/chenditc/investment_data/releases/download/$ReleaseTag/qlib_bin.manifest.json"
$manifest = Invoke-RestMethod $manifestUrl @webOptions
if ($manifest.release_tag -ne $ReleaseTag) {
    throw '校验文件与预期发布版本不一致。'
}

Write-Host "校验 $archive ..."
$file = Get-Item -LiteralPath $archive
$expectedHash = [string]$manifest.archive_sha256 -replace '^sha256:', ''
$actualHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
if ($file.Length -ne [long]$manifest.archive_size_bytes -or $actualHash -ine $expectedHash) {
    throw "数据包大小或 SHA256 不匹配：$archive"
}

New-Item -ItemType Directory -Force -Path $target | Out-Null
tar -xzf $archive -C $target --strip-components=1
if ($LASTEXITCODE -ne 0) {
    throw "解压失败：$archive"
}
if (-not (Test-Path (Join-Path $target 'calendars')) -or -not (Test-Path (Join-Path $target 'features'))) {
    throw "解压后缺少 Qlib 目录：$target"
}
Write-Host "已安装 Qlib 数据：$target"
