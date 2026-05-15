param(
    [string]$StackName = "Spot-Tracker",
    [string]$Region = "us-east-1",
    [string]$CsvBucket = "",
    [string]$CsvPrefix = "csvs",
    [string]$EnvFile = ".env",
    [string]$SpotifyCacheFile = ".spotify_cache",
    [string]$WebPrefix = "spotify_tracker",
    [switch]$SkipBuild,
    [switch]$SkipUiUpload
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Set-EnvFromFile {
    param([string]$Path)

    if (-not (Test-Path $Path)) {
        return
    }

    Get-Content $Path | ForEach-Object {
        if ($_ -match '^\s*#' -or $_ -match '^\s*$') {
            return
        }

        $parts = $_ -split '=', 2
        if ($parts.Count -ne 2) {
            return
        }

        $name = $parts[0].Trim()
        $value = $parts[1].Trim()

        if ($value.StartsWith('"') -and $value.EndsWith('"') -and $value.Length -ge 2) {
            $value = $value.Substring(1, $value.Length - 2)
        }

        [Environment]::SetEnvironmentVariable($name, $value, "Process")
    }
}

function Require-EnvVar {
    param([string]$Name)

    $value = [Environment]::GetEnvironmentVariable($Name, "Process")
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "Missing required environment variable: $Name"
    }
}

Set-EnvFromFile -Path $EnvFile

# Backward compatibility with older key names
if (-not $env:SPOTIFY_CLIENT_ID -and $env:SPOTIPY_CLIENT_ID) {
    $env:SPOTIFY_CLIENT_ID = $env:SPOTIPY_CLIENT_ID
}
if (-not $env:SPOTIFY_CLIENT_SECRET -and $env:SPOTIPY_CLIENT_SECRET) {
    $env:SPOTIFY_CLIENT_SECRET = $env:SPOTIPY_CLIENT_SECRET
}
if (-not $env:SPOTIFY_REDIRECT_URI -and $env:SPOTIPY_REDIRECT_URI) {
    $env:SPOTIFY_REDIRECT_URI = $env:SPOTIPY_REDIRECT_URI
}

if ([string]::IsNullOrWhiteSpace($CsvBucket)) {
    if (-not [string]::IsNullOrWhiteSpace($env:CSV_BUCKET)) {
        $CsvBucket = $env:CSV_BUCKET
    }
}

if (-not [string]::IsNullOrWhiteSpace($env:CSV_PREFIX)) {
    $CsvPrefix = $env:CSV_PREFIX
}

if ([string]::IsNullOrWhiteSpace($CsvBucket)) {
    throw "CSV bucket is required. Set CSV_BUCKET in .env or pass -CsvBucket."
}

Require-EnvVar -Name "SPOTIFY_CLIENT_ID"
Require-EnvVar -Name "SPOTIFY_CLIENT_SECRET"
Require-EnvVar -Name "SPOTIFY_REDIRECT_URI"

aws s3api head-bucket --bucket $CsvBucket 2>$null
if ($LASTEXITCODE -ne 0) {
    aws s3 mb "s3://$CsvBucket" | Out-Null
}

if (-not $SkipBuild) {
    sam build
}

$overrides = @(
    "CsvBucketName=$CsvBucket",
    "SpotifyClientId=$($env:SPOTIFY_CLIENT_ID)",
    "SpotifyClientSecret=$($env:SPOTIFY_CLIENT_SECRET)",
    "SpotifyRedirectUri=$($env:SPOTIFY_REDIRECT_URI)"
)

sam deploy `
    --stack-name $StackName `
    --region $Region `
    --resolve-s3 `
    --capabilities CAPABILITY_IAM `
    --no-confirm-changeset `
    --no-fail-on-empty-changeset `
    --parameter-overrides $overrides

$outputsJson = aws cloudformation describe-stacks --stack-name $StackName --query "Stacks[0].Outputs" --output json
$outputs = $outputsJson | ConvertFrom-Json

$apiUrl = ($outputs | Where-Object { $_.OutputKey -eq "ApiUrl" } | Select-Object -First 1).OutputValue
$webUrl = ($outputs | Where-Object { $_.OutputKey -eq "WebDistributionUrl" } | Select-Object -First 1).OutputValue
$webBucket = aws cloudformation describe-stack-resource --stack-name $StackName --logical-resource-id SpotifyWebBucket --query "StackResourceDetail.PhysicalResourceId" --output text

$cacheKey = if ([string]::IsNullOrWhiteSpace($CsvPrefix)) { "spotify_token_cache.json" } else { "$CsvPrefix/spotify_token_cache.json" }
if (Test-Path $SpotifyCacheFile) {
    aws s3 cp $SpotifyCacheFile ("s3://$CsvBucket/$cacheKey") | Out-Null
}

if (-not $SkipUiUpload) {
    if (-not [string]::IsNullOrWhiteSpace($apiUrl)) {
        @{ apiBaseUrl = $apiUrl.TrimEnd('/') } | ConvertTo-Json | Set-Content -Path "app-config.json" -Encoding UTF8
    }

    $normalizedWebPrefix = $WebPrefix.Trim('/')
    $webPrefixPath = if ([string]::IsNullOrWhiteSpace($normalizedWebPrefix)) { "" } else { "$normalizedWebPrefix/" }

    if (Test-Path "index.html") {
        aws s3 cp "index.html" ("s3://$webBucket/index.html") --content-type "text/html" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
        aws s3 cp "index.html" ("s3://$webBucket/" + $webPrefixPath + "index.html") --content-type "text/html" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
        if (-not [string]::IsNullOrWhiteSpace($webPrefixPath)) {
            aws s3api put-object --bucket $webBucket --key $webPrefixPath --body "index.html" --content-type "text/html" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
        }
    }

    if (Test-Path "index.css") {
        aws s3 cp "index.css" ("s3://$webBucket/index.css") --content-type "text/css" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
        aws s3 cp "index.css" ("s3://$webBucket/" + $webPrefixPath + "index.css") --content-type "text/css" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
    }

    if (Test-Path "index.js") {
        aws s3 cp "index.js" ("s3://$webBucket/index.js") --content-type "application/javascript" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
        aws s3 cp "index.js" ("s3://$webBucket/" + $webPrefixPath + "index.js") --content-type "application/javascript" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
    }

    if (Test-Path "app-config.example.json") {
        aws s3 cp "app-config.example.json" ("s3://$webBucket/app-config.example.json") --content-type "application/json" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
    }

    if (Test-Path "app-config.json") {
        aws s3 cp "app-config.json" ("s3://$webBucket/app-config.json") --content-type "application/json" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
        aws s3 cp "app-config.json" ("s3://$webBucket/" + $webPrefixPath + "app-config.json") --content-type "application/json" --cache-control "no-cache, no-store, must-revalidate" | Out-Null
    }
}

Write-Host "Deploy complete."
Write-Host "API URL: $apiUrl"
Write-Host "Web URL: $webUrl"
if (-not [string]::IsNullOrWhiteSpace($WebPrefix)) { Write-Host "Web endpoint: $($webUrl.TrimEnd('/'))/$($WebPrefix.Trim('/'))/" }
Write-Host "CSV bucket: $CsvBucket"
