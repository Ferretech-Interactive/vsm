<#
Signs a release's SHA256SUMS.txt for Linux managers, then checks the signature the way they will.

    .\packaging\windows\sign-sums.ps1 -File build\release\SHA256SUMS.txt -Tag v0.1.0

Writes <File>.minisig with the trusted comment "vsm <Tag>". minisign asks for the key's
passphrase in this terminal. Run by release.ps1 for every release; can be run alone to rehearse
(with -Key pointing at a throwaway key and -PublicKey at its public key).

The signature is then checked twice: by minisign against each key pinned in vsm/core/signing.py,
and by the manager's own verifier, so nothing is uploaded that a Linux manager would refuse.

One-time setup (keep the .key file and its passphrase backed up offline):
    winget install jedisct1.minisign
    minisign -G -p minisign.pub -s $env:USERPROFILE\.minisign\vsm-release.key
Then put the second line of minisign.pub into PUBLIC_KEYS in vsm/core/signing.py.
#>
param(
    [string]$File,
    [string]$Tag,
    # The minisign secret key. Default: $env:VSM_MINISIGN_KEY, else %USERPROFILE%\.minisign\vsm-release.key
    [string]$Key = $(if ($env:VSM_MINISIGN_KEY) { $env:VSM_MINISIGN_KEY } else { Join-Path $env:USERPROFILE ".minisign\vsm-release.key" }),
    # Check against this public key instead of the pinned ones (rehearsals only).
    [string]$PublicKey,
    # Only check that minisign, the key and a pinned public key are present (release.ps1 pre-flight).
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")

$minisign = (Get-Command minisign -ErrorAction SilentlyContinue).Source
if (-not $minisign) { throw "minisign was not found. Install it: winget install jedisct1.minisign" }
if (-not (Test-Path $Key -PathType Leaf)) { throw "The release signing key was not found at $Key. Set VSM_MINISIGN_KEY or pass -Key." }

$pinned = @([regex]::Matches((Get-Content -Raw (Join-Path $root "vsm\core\signing.py")), '"(RW[A-Za-z0-9+/]{54})"') | ForEach-Object { $_.Groups[1].Value })
$keys = if ($PublicKey) { @($PublicKey) } else { $pinned }
if (-not $keys) { throw "No public key is pinned in vsm/core/signing.py (PUBLIC_KEYS), so no Linux manager could accept a signature." }

$python = @((Join-Path $root ".venv\Scripts\python.exe"), (Join-Path $root "build\windows\venv\Scripts\python.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $python) { throw "No Python virtualenv with the manager's dependencies was found (.venv)." }
if ($CheckOnly) { return }
if (-not $File -or -not $Tag) { throw "Pass -File and -Tag." }

$File = (Resolve-Path $File).Path
$signature = "$File.minisig"
Remove-Item $signature -ErrorAction SilentlyContinue
& $minisign -S -s $Key -m $File -x $signature -t "vsm $Tag"
if ($LASTEXITCODE -or -not (Test-Path $signature)) { throw "Signing $File failed." }

# minisign itself: valid for at least one key the manager accepts.
$accepted = $false
foreach ($k in $keys) {
    & $minisign -V -q -P $k -m $File -x $signature 2>$null
    if (-not $LASTEXITCODE) { $accepted = $true; break }
}
if (-not $accepted) { Remove-Item $signature; throw "The signature does not verify against any pinned public key. Was the right key used?" }

# The manager's verifier, with the same trusted comment it will require.
$check = @((Join-Path $PSScriptRoot "verify-signature.py"), $File, $signature, "vsm $Tag") + @($PublicKey | Where-Object { $_ })
& $python -I @check
if ($LASTEXITCODE) { Remove-Item $signature; throw "The manager's verifier refused the signature." }
Write-Host "Signed $(Split-Path $File -Leaf) for $Tag."
