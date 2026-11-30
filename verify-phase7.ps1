# verify-phase7.ps1  — READ-ONLY Phase 7 + 7B verification
# Nothing is modified. Every check either greps a file, checks a path, or
# calls /openapi.json. Run with:  powershell -ExecutionPolicy Bypass -File .\verify-phase7.ps1

$ErrorActionPreference = "Continue"
$root = "C:\Users\ADEGOKE\Desktop\auditflow"
Set-Location $root

function Section($name) { Write-Host "`n=============================================================" -ForegroundColor Cyan; Write-Host " $name" -ForegroundColor Cyan; Write-Host "=============================================================" -ForegroundColor Cyan }
function Pass($m) { Write-Host "  PASS: $m" -ForegroundColor Green }
function Fail($m) { Write-Host "  FAIL: $m" -ForegroundColor Red }
function Info($m) { Write-Host "  INFO: $m" -ForegroundColor Yellow }
function Proves($m) { Write-Host "  proves -> $m" -ForegroundColor Magenta }

Write-Host "Working dir: $(Get-Location)"
Write-Host "Script started: $(Get-Date -Format o)"

# ---------------------------------------------------------------
Section "S1 - FIX-1: does 'blocked' (R7) route reach 'investigate'?"
# ---------------------------------------------------------------
$build = "app\graph\build.py"
if (Test-Path $build) {
    $b = Get-Content $build -Raw
    if ($b -match 'if r in \("needs_review", "needs_review_note", "blocked"\)') {
        Pass "FIX-1 already applied: 'blocked' included in route -> investigate"
    } elseif ($b -match 'if r in \("needs_review", "needs_review_note"\):') {
        Fail "FIX-1 CONFIRMED: 'blocked' is NOT in the investigate condition"
        Write-Host "     Exact line in _after_route:" -ForegroundColor Red
        Select-String -Path $build -Pattern 'if r in \("needs_review"' | ForEach-Object { Write-Host "       line $($_.LineNumber): $($_.Line.Trim())" -ForegroundColor Red }
    } else {
        Info "Could not find _after_route match; paste app\graph\build.py manually"
    }
}
Proves "P7B-8 Done-when - R7 admin override must be reachable"

# ---------------------------------------------------------------
Section "S2 - FIX-2: does approve-with-edits re-validate?"
# ---------------------------------------------------------------
if (Test-Path $build) {
    if ((Get-Content $build -Raw) -match 'validate_after_approve') {
        Pass "FIX-2 already applied: 'validate_after_approve' present"
    } else {
        Fail "FIX-2 CONFIRMED: 'validate_after_approve' nowhere in build.py"
        Write-Host "     Current _after_approve loop-back branches:" -ForegroundColor Red
        Select-String -Path $build -Pattern 'return "approve"' | ForEach-Object { Write-Host "       line $($_.LineNumber): $($_.Line.Trim())" -ForegroundColor Red }
    }
}
Proves "P7B-3 Done-when - hard flag blocks approve *until fixed*"

# ---------------------------------------------------------------
Section "S3 - FIX-3: audit/decision BEFORE graph.invoke?"
# ---------------------------------------------------------------
$main = "app\main.py"
if (Test-Path $main) {
    $m = Get-Content $main -Raw
    $iIns = $m.IndexOf("insert_decision")
    $iInv = $m.IndexOf("graph.invoke")
    if ($iIns -ge 0 -and $iInv -ge 0) {
        if ($iIns -lt $iInv) {
            Fail "FIX-3 CONFIRMED: insert_decision (byte $iIns) comes BEFORE graph.invoke (byte $iInv)"
            Write-Host "     If graph.invoke raises, DB says decision made but graph is still paused." -ForegroundColor Red
        } else {
            Pass "FIX-3 already applied: graph.invoke runs first"
        }
    } else {
        Info "Could not locate insert_decision / graph.invoke in main.py"
    }
}
Proves "P7B-2 + P7B-7 Done-when - audit reflects COMMITTED decisions"

# ---------------------------------------------------------------
Section "S4 - FIX-4: is 'record_version' in the review packet?"
# ---------------------------------------------------------------
$approve = "app\graph\nodes\approve.py"
if (Test-Path $approve) {
    if ((Get-Content $approve -Raw) -match 'record_version') {
        Pass "FIX-4 already applied: 'record_version' in approve packet"
    } else {
        Fail "FIX-4 CONFIRMED: approve.py has NO 'record_version' - frontend cannot submit a valid decision"
    }
}
Proves "Phase 8.3 Review screen can submit decisions"

# ---------------------------------------------------------------
Section "S5 - FIX-5: does POST /records/{id}/investigator-answer exist?"
# ---------------------------------------------------------------
if ((Get-Content $main -Raw) -match 'investigator-answer') {
    Pass "FIX-5 already applied"
} else {
    Fail "FIX-5 CONFIRMED: no /investigator-answer endpoint in main.py"
}
Proves "Phase 7 Done-when - 'the answer resumes the same run'"

# ---------------------------------------------------------------
Section "S6 - P7-3: does restart test use PostgresSaver or MemorySaver?"
# ---------------------------------------------------------------
$tp = "tests\test_reviewer_pause.py"
if (Test-Path $tp) {
    $tc = Get-Content $tp -Raw
    if ($tc -match 'PostgresSaver|build_graph_persistent') { Pass "PostgresSaver used - test CAN survive container restart" }
    elseif ($tc -match 'MemorySaver') { Fail "P7-3 CONFIRMED: test uses MemorySaver - CANNOT prove container restart" }
    else { Info "No checkpointer reference - paste test_reviewer_pause.py" }
    Write-Host "  Checkpointer lines found:" -ForegroundColor Yellow
    Select-String -Path $tp -Pattern 'Saver|checkpointer' | ForEach-Object { Write-Host "    line $($_.LineNumber): $($_.Line.Trim())" -ForegroundColor Yellow }
}
Proves "Master prompt Phase 7 - 'redeploy (or restart containers), answer all 20'"

# ---------------------------------------------------------------
Section "S7 - P7-4: does test force a RAISE, or only 'not_available'?"
# ---------------------------------------------------------------
$ti = "tests\test_investigator.py"
if (Test-Path $ti) {
    $tci = Get-Content $ti -Raw
    $hasRaise = $tci -match 'raise\s+(RuntimeError|Exception|TimeoutError)'
    $hasNA    = $tci -match 'not_available'
    if ($hasRaise) { Pass "Test raises inside a tool - proves forced-failure path" }
    elseif ($hasNA) { Fail "P7-4 CONFIRMED: test only covers 'not_available' (a SUCCESS status), not a raise" }
    else { Info "Neither 'raise' nor 'not_available' found - paste test_investigator.py" }
    Write-Host "  Relevant lines:" -ForegroundColor Yellow
    Select-String -Path $ti -Pattern 'raise|not_available|stub' | ForEach-Object { Write-Host "    line $($_.LineNumber): $($_.Line.Trim())" -ForegroundColor Yellow }
}
Proves "Master prompt Phase 7 - 'A forced tool failure sends the document to a human with the original flags'"

# ---------------------------------------------------------------
Section "S8 - P7-6: do exam results exist (agent on vs agent off)?"
# ---------------------------------------------------------------
if (Test-Path "eval\results") {
    $rf = Get-ChildItem "eval\results" -File -ErrorAction SilentlyContinue
    if ($rf) { Pass "eval/results/ has $($rf.Count) file(s)"; $rf | ForEach-Object { Info $_.Name } }
    else { Fail "P7-6 CONFIRMED: eval/results/ is empty - silent-error comparison impossible" }
} else {
    Fail "P7-6 CONFIRMED: eval\results\ directory does not exist"
}
Proves "Master prompt Phase 7 - 'exam shows no increase in silent errors with agent enabled'"

# ---------------------------------------------------------------
Section "S9 - Test inventory"
# ---------------------------------------------------------------
if (Test-Path "tests") {
    Write-Host "  Test files present:" -ForegroundColor Yellow
    Get-ChildItem "tests" -Filter "test_*.py" | ForEach-Object { Info $_.Name }
}
$collect = & python -m pytest --collect-only -q 2>&1
if ($LASTEXITCODE -eq 0 -or $collect) {
    $hits = $collect | Select-String 'restart|resume|409|conflict|idempotent|modify|investigat|audit|r7|round|blocked|forced'
    if ($hits) {
        Write-Host "`n  Matching Done-when keywords:" -ForegroundColor Yellow
        $hits | ForEach-Object { Write-Host "    $($_.Line)" -ForegroundColor Yellow }
    } else {
        Info "No test names match the Done-when keywords"
    }
} else {
    Info "pytest --collect-only produced no output"
}

# ---------------------------------------------------------------
Section "S10 - Phase 8 endpoint checklist (via /openapi.json)"
# ---------------------------------------------------------------
$paths = @()
try {
    $spec = Invoke-RestMethod -Uri "http://localhost:8000/openapi.json" -TimeoutSec 5
    $paths = $spec.paths.PSObject.Properties.Name
    Pass "Server reachable - $($paths.Count) routes registered"
    Write-Host "`n  All registered routes:" -ForegroundColor Yellow
    $paths | Sort-Object | ForEach-Object { Write-Host "    $_" -ForegroundColor Yellow }
} catch {
    Info "Server not running on :8000 - SKIPPING endpoint checks."
    Info "To enable: in another PowerShell window, run:  uvicorn app.main:app --reload"
    Info "Then re-run this script."
}

if ($paths.Count -gt 0) {
    Write-Host "`n  Phase 8 prerequisites:" -ForegroundColor Yellow
    $needed = @(
        "/records",
        "/records/{record_id}",
        "/records/{record_id}/pending",
        "/records/{record_id}/events",
        "/pipeline/overview",
        "/audit",
        "/records/{record_id}/investigator-answer",
        "/batches",
        "/signin",
        "/me"
    )
    foreach ($n in $needed) {
        $alt = $n -replace "\{record_id\}","{id}"
        if ($paths -contains $n -or $paths -contains $alt) {
            Pass "endpoint $n exists"
        } else {
            Fail "endpoint $n MISSING"
        }
    }
}

# ---------------------------------------------------------------
Section "S11 - Targeted tests: pause + investigator"
# ---------------------------------------------------------------
if (Test-Path "tests\test_reviewer_pause.py") {
    Write-Host "  Running test_reviewer_pause.py ..." -ForegroundColor Yellow
    & python -m pytest tests\test_reviewer_pause.py -q --no-header 2>&1 | ForEach-Object { Write-Host "    $_" }
}
if (Test-Path "tests\test_investigator.py") {
    Write-Host "  Running test_investigator.py ..." -ForegroundColor Yellow
    & python -m pytest tests\test_investigator.py -q --no-header 2>&1 | ForEach-Object { Write-Host "    $_" }
}

# ---------------------------------------------------------------
Write-Host "`n=============================================================" -ForegroundColor Cyan
Write-Host " Verification complete at $(Get-Date -Format o)" -ForegroundColor Cyan
Write-Host " Paste the whole output back." -ForegroundColor Cyan
Write-Host "=============================================================" -ForegroundColor Cyan