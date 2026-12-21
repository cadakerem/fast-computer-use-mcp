[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Source   = Join-Path $RepoRoot 'src\WinCuaHelper.cs'
$Output   = Join-Path $RepoRoot 'src\WinCuaHelper.exe'

$NetFramework = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319'
$Csc = Join-Path $NetFramework 'csc.exe'
$Wpf = Join-Path $NetFramework 'WPF'

if (-not (Test-Path $Csc)) {
    throw "C# compiler not found at: $Csc"
}

if (-not (Test-Path $Source)) {
    throw "Source file not found at: $Source"
}

Write-Host "Building WinCuaHelper.exe..." -ForegroundColor Cyan

& $Csc `
    /nologo `
    /target:exe `
    /platform:x64 `
    /optimize+ `
    /out:$Output `
    /r:"System.dll" `
    /r:"System.Core.dll" `
    /r:"System.Drawing.dll" `
    /r:"System.Windows.Forms.dll" `
    /r:"System.Web.Extensions.dll" `
    /r:"$Wpf\UIAutomationClient.dll" `
    /r:"$Wpf\UIAutomationTypes.dll" `
    /r:"$Wpf\WindowsBase.dll" `
    $Source

if ($LASTEXITCODE -ne 0) {
    throw "Compilation failed with exit code $LASTEXITCODE"
}

$FileInfo = Get-Item $Output
Write-Host "Built successfully: $($FileInfo.FullName) ($($FileInfo.Length) bytes)" -ForegroundColor Green
