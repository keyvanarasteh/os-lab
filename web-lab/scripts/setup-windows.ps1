# Web Lab setup on Windows: check the Rust toolchain, then build the engine.
# Called by the console's "Install dependencies" action; needs no make or bash.
$ErrorActionPreference = 'Stop'
$browser = Join-Path (Split-Path -Parent $PSScriptRoot) 'browser'

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    Write-Error 'cargo is required. Install Rust from https://rustup.rs, then run this setup again.'
}
cargo --version
Write-Host 'Building the Web Lab engine (cargo build --release)...'
Push-Location $browser
try {
    cargo build --release
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
Write-Host 'Engine built: web-lab\browser\target\release\weblab.exe'
