[CmdletBinding()]
param(
    [string]$Repository,
    [string]$AdminUser = "demo-admin",
    [int]$FrontendPort = 8081,
    [switch]$Rebuild
)

$ErrorActionPreference = "Stop"
if (-not $Repository) {
    $parent = Split-Path -Parent $PSScriptRoot
    $Repository = if (Test-Path -LiteralPath (Join-Path $parent "compose.yaml")) {
        $parent
    } else {
        Join-Path $parent "EHR-Insight-and-clinical-validator"
    }
}
$Repository = (Resolve-Path -LiteralPath $Repository).Path

function Invoke-Docker {
    $result = & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed (exit $LASTEXITCODE)." }
    $result
}

function Assert-Condition($Condition, $Message) {
    if (-not $Condition) { throw $Message }
}

function Invoke-App($Method, $Route, $Payload) {
    $params = @{ Uri = "http://127.0.0.1:8000/api/v1$Route"; Method = $Method; TimeoutSec = 20; UseBasicParsing = $true }
    if ($script:headers) { $params.Headers = $script:headers }
    if ($null -ne $Payload) {
        $params.ContentType = "application/json"
        $params.Body = $Payload | ConvertTo-Json -Depth 5 -Compress
    }
    try {
        $reply = Invoke-WebRequest @params
        $script:lastRequestId = [string]($reply.Headers["X-Request-ID"] | Select-Object -First 1)
        $reply.Content | ConvertFrom-Json
    } catch {
        $status = $_.Exception.Response.StatusCode
        throw "Application $Method request failed (HTTP $([int]$status))."
    }
}

function Read-Counts {
    $sql = "SELECT (SELECT count(*) FROM ehr_users), (SELECT count(*) FROM ehr_documents), (SELECT count(embedding) FROM ehr_chunks), (SELECT count(*) FROM ehr_workflows), (SELECT coalesce(sum(json_array_length(reviews)), 0) FROM ehr_workflows)"
    (Invoke-Docker compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U ehr -d ehr -c $sql).Trim()
}

Push-Location -LiteralPath $Repository
$script:headers = $null
$scratchContainer = $null
$saved = @{}
foreach ($name in @("POSTGRES_PASSWORD", "PGPASSWORD", "EHR_TEST_POSTGRES_URL", "EHR_DATABASE_PASSWORD_FILE", "EHR_OPENAI_ENABLED", "EHR_E2E_PASSWORD", "EHR_E2E_URL", "EHR_E2E_USER", "EHR_E2E_BROWSER")) {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
try {
    Invoke-Docker info --format "Docker Engine {{.ServerVersion}}"
    Invoke-Docker compose config --quiet
    if ($Rebuild) {
        $env:EHR_OPENAI_ENABLED = "false"
        Invoke-Docker compose up -d --build --wait --wait-timeout 120 backend frontend
    }
    Invoke-Docker compose ps
    $ready = Invoke-WebRequest -Uri "http://127.0.0.1:8000/ready" -TimeoutSec 6
    $front = Invoke-WebRequest -Uri "http://127.0.0.1:$FrontendPort/" -TimeoutSec 6
    Assert-Condition ($ready.StatusCode -eq 200 -and $front.StatusCode -eq 200) "Compose endpoints are unhealthy."
    Invoke-Docker compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U ehr -d ehr -c "SELECT version(); SELECT extversion FROM pg_extension WHERE extname='vector'; SELECT version_num FROM alembic_version; SELECT format_type(atttypid,atttypmod) FROM pg_attribute WHERE attrelid='ehr_chunks'::regclass AND attname='embedding';"

    Invoke-Docker compose exec -T backend python -c "from sqlalchemy.engine import make_url; from src.platform_v2.settings import get_settings; s=get_settings(); assert make_url(s.database_url).get_backend_name()=='postgresql'; print('Backend uses PostgreSQL')"
    try {
        Invoke-Docker compose exec -T backend python -c "from src.platform_v2.settings import get_settings; from urllib.request import urlopen; s=get_settings(); print('Ollama HTTP', urlopen(f'http://{s.ollama_host}:{s.ollama_port}/api/version',timeout=3).status)"
    } catch { Write-Warning "Container-to-Ollama reachability check failed." }
    if (-not $env:EHR_E2E_PASSWORD) {
        $secret = Read-Host "Enter the local synthetic administrator password" -AsSecureString
        $env:EHR_E2E_PASSWORD = [System.Net.NetworkCredential]::new("", $secret).Password
    }
    $login = Invoke-App "Post" "/auth/login" @{ username = $AdminUser; password = $env:EHR_E2E_PASSWORD }
    $script:headers = @{ Authorization = "Bearer " + $login.access_token }
    $identity = Invoke-App "Get" "/me" $null
    $pending = @(Invoke-App "Get" "/workflows?pending_only=true" $null)
    $matches = @(
        foreach ($item in $pending) {
            $path = "/patients/$($item.patient_id)"
            $document = Invoke-App "Get" "$path/documents/$($item.document_id)" $null
            if ($document.name -ceq "synthetic-conflict.txt") { $item }
        }
    )
    Assert-Condition ($matches.Count -le 1) "Multiple pending runs match the exact synthetic filename. No decision was submitted."
    if ($matches.Count -eq 1) {
        $target = $matches[0]
        $route = "/patients/$($target.patient_id)/workflows/$($target.id)"
        $beforeReview = Invoke-App "Get" $route $null
        $conflicts = @($beforeReview.report.findings | Where-Object { $_.code -eq "conflicting_laboratory" })
        Assert-Condition ($conflicts.Count -gt 0) "The selected synthetic run has no laboratory conflict. No decision was submitted."
        $headings = '^(diagnoses|diagnosis|symptoms|medications|allergies|laboratory|labs|procedures|encounters|history|assessment|findings|impression|plan|results|demographics)\s*:\s*$'
        foreach ($finding in @($beforeReview.report.findings | Where-Object { $_.code -eq "duplicate_content" })) {
            $sources = @($beforeReview.report.evidence | Where-Object { $_.id -in $finding.citations })
            $body = @($sources | ForEach-Object { $_.snippet -split '\r?\n' } | Where-Object { $_.Trim() -and $_.Trim() -notmatch $headings })
            if ($sources.Count -lt 2) { "Duplicate finding lacks paired evidence." }
            elseif ($body.Count) { "Duplicate finding cites repeated content beyond headings." }
            else { "Duplicate finding contains section headings only." }
        }
        $note = "Synthetic release verification. Rejected because the laboratory entries conflict."
        $review = Invoke-App "Post" "$route/review" @{ decision = "rejected"; notes = $note }
        $reviewRequestId = $script:lastRequestId
        $record = $review.reviews[-1]
        Assert-Condition ($review.status -eq "rejected" -and $record.reviewer_id -eq $identity.id -and $record.notes -eq $note -and $record.reviewed_at) "Review metadata did not match."
        $again = @(Invoke-App "Get" "/workflows?pending_only=true" $null)
        Assert-Condition ($target.id -notin $again.id) "Reviewed run remained in the pending queue."
        $audit = @(Invoke-App "Get" "/audit" $null | Where-Object { $_.actor -eq $identity.id -and $_.action -eq "review_validation" -and $_.request_id -eq $reviewRequestId })
        Assert-Condition ($audit.Count -gt 0) "Matching review audit event was not present."
        "Existing synthetic review rejected, recorded, and removed from the queue."
    } else {
        "No pending run matched synthetic-conflict.txt. No decision was submitted."
    }

    $before = Read-Counts
    Invoke-Docker compose restart postgres
    $recovered = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            if ((Invoke-WebRequest -Uri "http://127.0.0.1:8000/ready" -TimeoutSec 2).StatusCode -eq 200) {
                $recovered = $true
                break
            }
        } catch { }
        Start-Sleep -Seconds 1
    }
    Assert-Condition $recovered "Backend did not recover after the PostgreSQL restart."
    $after = Read-Counts
    Assert-Condition ($before -ceq $after) "Counts shifted across the database restart. Check for concurrent writes."
    if ($matches.Count -eq 1) {
        $persisted = Invoke-App "Get" $route $null
        Assert-Condition ($persisted.status -eq "rejected" -and $persisted.reviews[-1].notes -eq $note) "Review history did not persist."
    }
    "Persistent users|documents|embeddings|workflows|reviews: $after"

    $image = @(Invoke-Docker compose images -q postgres)[0]
    Assert-Condition $image "The running Compose PostgreSQL image could not be resolved."
    $name = "ehr-verify-" + [Guid]::NewGuid().ToString("N").Substring(0, 12)
    $randomBytes = New-Object byte[] 32
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($randomBytes)
    } finally {
        $generator.Dispose()
    }
    $credential = [Convert]::ToBase64String($randomBytes)
    [Environment]::SetEnvironmentVariable("POSTGRES_PASSWORD", $credential, "Process")
    Invoke-Docker run -d --rm --name $name --tmpfs /var/lib/postgresql/data --publish 127.0.0.1::5432 --env POSTGRES_PASSWORD --env POSTGRES_DB=ehr_verify $image | Out-Null
    $scratchContainer = $name
    $binding = Invoke-Docker port $name "5432/tcp" | Select-Object -First 1
    $port = [int]($binding.Split(":")[-1])
    $available = $false
    for ($i = 0; $i -lt 30; $i++) {
        & docker exec $name pg_isready -h 127.0.0.1 -U postgres -d ehr_verify *> $null
        if ($LASTEXITCODE -eq 0) { $available = $true; break }
        Start-Sleep -Seconds 1
    }
    Assert-Condition $available "Disposable PostgreSQL did not become ready."
    [Environment]::SetEnvironmentVariable("PGPASSWORD", $credential, "Process")
    Remove-Item Env:EHR_DATABASE_PASSWORD_FILE -ErrorAction SilentlyContinue
    $env:EHR_TEST_POSTGRES_URL = "postgresql+psycopg://postgres@127.0.0.1:${port}/ehr_verify"
    $env:EHR_OPENAI_ENABLED = "false"
    & .\.venv\Scripts\python.exe -m pytest -q tests/test_postgres.py
    if ($LASTEXITCODE -ne 0) { throw "Isolated PostgreSQL tests failed." }

    $env:EHR_E2E_URL = "http://127.0.0.1:$FrontendPort"
    $env:EHR_E2E_USER = $AdminUser
    if (-not $env:EHR_E2E_BROWSER) { $env:EHR_E2E_BROWSER = "chrome" }
    $runtime = Invoke-App "Get" "/config" $null
    Assert-Condition ($runtime.answering -ne "openai_synthetic") "Docker Playwright was skipped because this backend can send paid OpenAI requests. Run with -Rebuild or disable OpenAI in the deployment first."
    Push-Location -LiteralPath "frontend"
    try {
        & npm.cmd run e2e
        if ($LASTEXITCODE -ne 0) { throw "Docker Playwright tests failed." }
    } finally {
        Pop-Location
    }
    $logLines = @(Invoke-Docker compose logs --no-color --tail 100 backend frontend postgres 2>&1)
    $errorLines = @($logLines | Where-Object {
        [string]$_ -match 'ERROR:|FATAL:|PANIC:|Traceback|\[error\]'
    })
    "Recent Compose logs contain $($errorLines.Count) error markers across $($logLines.Count) lines. Log contents are withheld."
} finally {
    if ($scratchContainer) { & docker stop $scratchContainer *> $null }
    foreach ($name in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], "Process")
    }
    $script:headers = $null
    Pop-Location
}
