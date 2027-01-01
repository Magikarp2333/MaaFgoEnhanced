using namespace System.Security.Cryptography.X509Certificates

param(
    [Parameter(Mandatory)][string]$File,
    [switch]$Sign,
    [switch]$TestTampering
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$target = (Get-Item -LiteralPath $File).FullName
$certificate = Join-Path $PSScriptRoot '..\signing\windows.cer'
$expected = [Convert]::ToHexString([IO.File]::ReadAllBytes($certificate))

if ($Sign) {
    if (!$env:WINDOWS_PFX_BASE64 -or !$env:WINDOWS_PFX_PASSWORD) {
        throw 'Missing Windows signing credentials'
    }
    # Pass only a certificate selector to SignTool. Never put passwords on
    # its command line or add the publisher to a trusted root store.
    $bytes = [Convert]::FromBase64String($env:WINDOWS_PFX_BASE64)
    $password = $env:WINDOWS_PFX_PASSWORD
    Remove-Item Env:WINDOWS_PFX_BASE64, Env:WINDOWS_PFX_PASSWORD
    $sdk = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
    $tool = Get-ChildItem -LiteralPath $sdk -Directory |
        Where-Object { $_.Name -match '^10\.\d+\.\d+\.\d+$' } |
        Sort-Object { [version]$_.Name } -Descending |
        ForEach-Object {
            foreach ($cpu in @($env:FLUTTER_HOST_ARCH, 'x64', 'x86')) {
                $exe = Join-Path $_.FullName "$cpu\signtool.exe"
                if (Test-Path -LiteralPath $exe -PathType Leaf) { $exe }
            }
        } | Select-Object -First 1
    if (!$tool) { throw 'Missing Windows SDK SignTool' }
    $store = [X509Store]::new('My', [StoreLocation]::CurrentUser)
    $flags = [X509KeyStorageFlags]::UserKeySet -bor [X509KeyStorageFlags]::PersistKeySet
    $cert = [X509Certificate2]::new($bytes, $password, $flags)
    [Array]::Clear($bytes, 0, $bytes.Length)
    $password = $null
    $imported = $false
    $entry = "Cert:\CurrentUser\My\$($cert.Thumbprint)"
    try {
        if (!$cert.HasPrivateKey -or $cert.GetRawCertDataString() -cne $expected) {
            throw 'The signing credential does not match the pinned Windows publisher'
        }
        if (Test-Path -LiteralPath $entry) { throw 'Refusing to replace an existing identity' }
        $store.Open([OpenFlags]::ReadWrite)
        $store.Add($cert)
        $imported = $true
        & $tool sign /s My /sha1 $cert.Thumbprint /fd SHA256 $target
        if ($LASTEXITCODE -ne 0) { throw 'SignTool did not sign the binary' }
    } finally {
        $store.Dispose()
        $cert.Dispose()
        if ($imported) { Remove-Item -LiteralPath $entry -DeleteKey -Confirm:$false }
    }
}

# WinVerifyTrust checks the PE image digest and the Authenticode signature.
# The only allowed chain error is CERT_E_UNTRUSTEDROOT for our exact DER.
if (-not ('MaaFgoAuthenticode' -as [type])) {
    Add-Type -Path (Join-Path $PSScriptRoot 'VerifyAuthenticode.cs')
}
$signer = [X509Certificate]::CreateFromSignedFile($target)
try {
    if ($signer.GetRawCertDataString() -cne $expected) { throw 'Unexpected Windows signer' }
} finally {
    $signer.Dispose()
}
if (![MaaFgoAuthenticode]::CheckImage($target)) { throw 'Invalid Authenticode signature' }

if ($TestTampering) {
    # Exercise the rejection path against an altered copy of the small GUI PE.
    $altered = Join-Path $env:RUNNER_TEMP "$([guid]::NewGuid()).exe"
    try {
        $image = [IO.File]::ReadAllBytes($target)
        $image[0x40] = $image[0x40] -bxor 1
        [IO.File]::WriteAllBytes($altered, $image)
        if ([MaaFgoAuthenticode]::CheckImage($altered)) { throw 'Modified PE was accepted' }
    } finally {
        if (Test-Path -LiteralPath $altered) { Remove-Item -LiteralPath $altered }
    }
}
Write-Output "Verified Authenticode signature and pinned publisher for $target"
