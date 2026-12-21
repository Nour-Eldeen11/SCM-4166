<#
.SYNOPSIS
    Local automated Build / Test / Deploy pipeline for SCM-4166 (Windows PowerShell).
    Runs from the current Git commit, stops immediately on any failure, builds
    version-tagged Docker images, loads into kind (if using kind) or uses Docker Desktop
    Kubernetes directly, deploys manifests + Secret, and verifies rollout status.
#>
param(
    [string]$Version = "v1.0.0",
    [string]$KindCluster = "scm-4166",
    [switch]$SkipDockerDeploy
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

$LogFile = Join-Path $RepoRoot "evidence\ci_pipeline.log"
New-Item -ItemType Directory -Force -Path (Split-Path $LogFile) | Out-Null

function Write-Log([string]$msg, [string]$color = "Gray") {
    Write-Host $msg -ForegroundColor $color
    [System.IO.File]::AppendAllText($LogFile, "$msg`r`n", [System.Text.UTF8Encoding]::new($false))
}

function Log-Step([string]$msg) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"
    Write-Log $line "Cyan"
}

[System.IO.File]::WriteAllText($LogFile, "=== SCM-4166 CI/CD Pipeline Run ===`r`n", [System.Text.UTF8Encoding]::new($false))

$Commit = (git rev-parse --short HEAD).Trim()
$ImageTag = "$Version-$Commit"
$ServiceAImg = "scm-4166-loan-service:$ImageTag"
$ServiceBImg = "scm-4166-availability-service:$ImageTag"
$Namespace = "scm-4166"

$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }

Log-Step "Git commit: $Commit | Images: $ServiceBImg, $ServiceAImg"

Log-Step "Stage 1: Validate assignment-config.json"
$cfgOut = & $Py -c "import json; c=json.load(open('assignment-config.json')); assert c['assignment_number']==4166; assert c['namespace']=='scm-4166'; print('Config OK:', c['project_name'])" 2>&1
$cfgOut | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Config validation"; exit 1 }

Log-Step "Stage 2: Compile proto3 contract into Python gRPC stubs"
& $Py -m grpc_tools.protoc -I proto --python_out=service_b_availability --grpc_python_out=service_b_availability proto/availability.proto 2>&1 | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Protobuf generation for Service B"; exit 1 }
& $Py -m grpc_tools.protoc -I proto --python_out=service_a_loan --grpc_python_out=service_a_loan proto/availability.proto 2>&1 | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Protobuf generation for Service A"; exit 1 }

Log-Step "Stage 3: Run automated test suite (stop on failure)"
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $Py -m pytest -v --tb=short tests/test_suite.py 2>&1 | ForEach-Object { Write-Log "$_" }
$ptExit = $LASTEXITCODE
$ErrorActionPreference = $prevPref
if ($ptExit -ne 0) { Log-Step "FAILED: Tests failed - aborting build & deploy"; exit 1 }

if ($SkipDockerDeploy) {
    Log-Step "SkipDockerDeploy set - Stages 1-3 PASSED. Exiting cleanly before container build."
    exit 0
}

Log-Step "Stage 4: Check Docker and Kubernetes cluster availability"
foreach ($tool in @("docker", "kubectl")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Log-Step "FAILED: Required tool '$tool' is not installed or not on PATH."
        exit 1
    }
}
$kubeContext = (kubectl config current-context).Trim()
Log-Step "Active Kubernetes context: $kubeContext"

Log-Step "Stage 5: Build version-tagged Docker images"
$ErrorActionPreference = "Continue"
docker build -f service_b_availability/Dockerfile -t $ServiceBImg . 2>&1 | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Service B image build"; exit 1 }
docker build -f service_a_loan/Dockerfile -t $ServiceAImg . 2>&1 | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Service A image build"; exit 1 }
$ErrorActionPreference = $prevPref

if ($kubeContext -eq "docker-desktop") {
    Log-Step "Stage 6: Docker Desktop context shares local Docker images (no kind load needed)"
} elseif (Get-Command kind -ErrorAction SilentlyContinue) {
    Log-Step "Stage 6: Load images into kind cluster '$KindCluster'"
    kind load docker-image $ServiceBImg --name $KindCluster 2>&1 | ForEach-Object { Write-Log "$_" }
    if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: kind load Service B"; exit 1 }
    kind load docker-image $ServiceAImg --name $KindCluster 2>&1 | ForEach-Object { Write-Log "$_" }
    if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: kind load Service A"; exit 1 }
} else {
    Log-Step "FAILED: Non-docker-desktop context '$kubeContext' and 'kind' is not installed."
    exit 1
}

Log-Step "Stage 7: Deploy manifests and Secret to namespace '$Namespace'"
if (-not $env:JWT_SECRET) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:JWT_SECRET = [Convert]::ToBase64String($bytes)
    Log-Step "Generated ephemeral runtime JWT_SECRET (not written to Git)"
}
kubectl apply -f k8s/namespace.yaml 2>&1 | ForEach-Object { Write-Log "$_" }
kubectl -n $Namespace create secret generic scm-4166-secrets --from-literal=JWT_SECRET="$($env:JWT_SECRET)" --dry-run=client -o yaml | kubectl apply -f - 2>&1 | ForEach-Object { Write-Log "$_" }
kubectl apply -f k8s/configmap.yaml -f k8s/service-b-deployment.yaml -f k8s/service-b-service.yaml -f k8s/service-a-deployment.yaml -f k8s/service-a-service.yaml 2>&1 | ForEach-Object { Write-Log "$_" }
kubectl -n $Namespace set image deployment/service-b-availability availability-service=$ServiceBImg 2>&1 | ForEach-Object { Write-Log "$_" }
kubectl -n $Namespace set image deployment/service-a-loan loan-service=$ServiceAImg 2>&1 | ForEach-Object { Write-Log "$_" }
kubectl -n $Namespace rollout status deployment/service-b-availability --timeout=120s 2>&1 | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Service B rollout"; exit 1 }
kubectl -n $Namespace rollout status deployment/service-a-loan --timeout=120s 2>&1 | ForEach-Object { Write-Log "$_" }
if ($LASTEXITCODE -ne 0) { Log-Step "FAILED: Service A rollout"; exit 1 }

Log-Step "SUCCESS: Pipeline completed for commit $Commit"
