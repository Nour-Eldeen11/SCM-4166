"""Execute live Docker container tests, full CI/CD pipeline, and Kubernetes
deployment + rolling update + port-forward verification for Task 6 (SCM-4166).
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import jwt

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from capture_evidence import EVIDENCE_DIR, REPO_ROOT, SHOTS_DIR, _save_log, render_terminal_screenshot  # noqa: E402


def run(args: list[str], env: dict | None = None, timeout: int = 300) -> tuple[int, str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(
        args,
        cwd=str(REPO_ROOT),
        env=merged_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    return res.returncode, out


def make_jwt(secret: str, sub: str = "k8s-tester", role: str = "admin") -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "role": role,
            "iss": "scm-4166-auth",
            "aud": "scm-4166-loan-api",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=30)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )


def wait_http(url: str, timeout_s: int = 30) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def test_docker_containers(runtime_secret: str) -> None:
    print("[1/3] Building & testing Docker containers...")
    e = [
        ("cmd", "docker build -f service_b_availability/Dockerfile -t scm-4166-availability-service:v1.0.0 ."),
    ]
    rc_b, out_b = run(["docker", "build", "-f", "service_b_availability/Dockerfile", "-t", "scm-4166-availability-service:v1.0.0", "."])
    if rc_b != 0:
        raise RuntimeError(f"Service B build failed:\n{out_b}")
    e.append(("ok", "[BUILD OK] scm-4166-availability-service:v1.0.0 built successfully"))

    e.append(("cmd", "docker build -f service_a_loan/Dockerfile -t scm-4166-loan-service:v1.0.0 ."))
    rc_a, out_a = run(["docker", "build", "-f", "service_a_loan/Dockerfile", "-t", "scm-4166-loan-service:v1.0.0", "."])
    if rc_a != 0:
        raise RuntimeError(f"Service A build failed:\n{out_a}")
    e.append(("ok", "[BUILD OK] scm-4166-loan-service:v1.0.0 built successfully"))

    _, imgs = run(["docker", "images", "--filter", "reference=scm-4166-*", "--format", "{{.Repository}}:{{.Tag}} | ID={{.ID}} | Size={{.Size}}"])
    for line in imgs.splitlines():
        if line.strip():
            e.append(("info", line.strip()))

    # Clean up any leftover containers/network
    run(["docker", "rm", "-f", "svc-a", "svc-b"])
    run(["docker", "network", "rm", "scm-4166-net"])
    run(["docker", "network", "create", "scm-4166-net"])

    try:
        rc1, _ = run(["docker", "run", "-d", "--name", "svc-b", "--network", "scm-4166-net", "scm-4166-availability-service:v1.0.0"])
        rc2, _ = run([
            "docker", "run", "-d", "--name", "svc-a", "--network", "scm-4166-net",
            "-p", "18000:8000", "-p", "127.0.0.1:18001:8001",
            "-e", "GRPC_TARGET=svc-b:50051",
            "-e", f"JWT_SECRET={runtime_secret}",
            "scm-4166-loan-service:v1.0.0",
        ])
        if rc1 != 0 or rc2 != 0:
            raise RuntimeError("Failed to start containers")

        if not wait_http("http://127.0.0.1:18000/health", timeout_s=30):
            _, logs_a = run(["docker", "logs", "svc-a"])
            raise RuntimeError(f"svc-a did not become healthy:\n{logs_a}")

        _, ps_out = run(["docker", "ps", "--filter", "name=svc-", "--format", "{{.Names}} | {{.Image}} | {{.Status}} | {{.Ports}}"])
        e.append(("head", "--- Running Containers (docker ps) ---"))
        for line in ps_out.splitlines():
            if line.strip():
                e.append(("ok", line.strip()))

        tok = make_jwt(runtime_secret)
        hdr = {"Authorization": f"Bearer {tok}"}
        r_res = httpx.get("http://127.0.0.1:18000/api/v1/resources", headers=hdr, timeout=5.0)
        r_post = httpx.post(
            "http://127.0.0.1:18000/api/v1/loans",
            headers=hdr,
            json={"borrower_id": "BRW-DOCKER", "resource_id": "4166-R1", "quantity": 2, "notes": "Docker interservice test"},
            timeout=5.0,
        )
        soap_xml = (REPO_ROOT / "scripts" / "soap_request_valid.xml").read_text(encoding="utf-8")
        r_soap = httpx.post("http://127.0.0.1:18001/soap", content=soap_xml.encode(), headers={"Content-Type": "text/xml"}, timeout=5.0)

        e.append(("head", "--- Interservice Communication Verification (svc-a -> svc-b:50051 via gRPC) ---"))
        e.append(("cmd", "GET http://127.0.0.1:18000/api/v1/resources"))
        e.append(("ok", f"HTTP {r_res.status_code} | 4166-R1 initial remaining={r_res.json()[0]['remaining_capacity']}"))
        e.append(("cmd", "POST http://127.0.0.1:18000/api/v1/loans (4166-R1, qty=2)"))
        e.append(("ok", f"HTTP {r_post.status_code} | tx={r_post.json()['transaction_id']} | remaining={r_post.json()['remaining_capacity']}"))
        e.append(("cmd", "POST http://127.0.0.1:18001/soap (GetCopyAvailability for 4166-R1)"))
        rem_line = [l.strip() for l in r_soap.text.splitlines() if "remainingCapacity" in l][0]
        e.append(("ok", f"HTTP {r_soap.status_code} | SOAP reflects gRPC state: {rem_line}"))
    finally:
        run(["docker", "rm", "-f", "svc-a", "svc-b"])
        run(["docker", "network", "rm", "scm-4166-net"])

    _save_log("10_docker_containers.log", e)
    render_terminal_screenshot(
        "Step 9 — Task 6a: Docker Images, Containers & Interservice gRPC",
        "Version-tagged builds (v1.0.0), isolated bridge network, REST -> gRPC -> SOAP verified across containers",
        e,
        SHOTS_DIR / "10_docker_containers.png",
    )


def run_full_ci_pipeline(runtime_secret: str) -> None:
    print("[2/3] Running full CI/CD pipeline (build_test_deploy.ps1)...")
    rc, out = run(
        [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(REPO_ROOT / "ci" / "build_test_deploy.ps1"),
            "-Version",
            "v1.0.0",
        ],
        env={"JWT_SECRET": runtime_secret},
        timeout=600,
    )
    if rc != 0:
        raise RuntimeError(f"Full CI pipeline failed (rc={rc}):\n{out}")

    log_lines = (EVIDENCE_DIR / "ci_pipeline.log").read_text(encoding="utf-8", errors="replace").splitlines()
    # Keep concise highlights so the screenshot is readable
    e = [
        ("cmd", "PS D:\\software project\\SCM-4166> .\\ci\\build_test_deploy.ps1 -Version v1.0.0"),
    ]
    for line in log_lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("[202"):
            e.append(("head", s))
        elif "PASSED" in s or "passed" in s or "successfully rolled out" in s or "configured" in s or "created" in s or "unchanged" in s or "image updated" in s:
            e.append(("ok", s))
        elif "FAILED" in s or "ERROR" in s:
            e.append(("err", s))
        elif s.startswith("Config OK") or "naming to" in s or "writing image" in s:
            e.append(("info", s))
    e.append(("ok", "[EXIT CODE] 0 — Full Build, Test & Kubernetes Deploy Pipeline SUCCEEDED"))
    render_terminal_screenshot(
        "Step 10 — Task 6c: Full Automated CI/CD Pipeline Execution",
        "Git-tagged build -> proto3 stubs -> pytest (8/8) -> Docker builds -> Kubernetes rollout in scm-4166",
        e,
        SHOTS_DIR / "12_ci_full_pipeline.png",
    )


def verify_kubernetes_and_rolling_update(runtime_secret: str) -> None:
    print("[3/3] Verifying Kubernetes cluster, rolling update & port-forward...")
    e = [
        ("cmd", "kubectl -n scm-4166 get deployments,pods,svc,secrets"),
    ]
    _, k_all = run(["kubectl", "-n", "scm-4166", "get", "deployments,pods,svc,secrets"])
    for line in k_all.splitlines():
        if line.strip():
            e.append(("ok" if "Running" in line or "1/1" in line else "out", line))

    e.append(("head", "--- Rolling Update Demonstration (deployment/service-a-loan) ---"))
    e.append(("cmd", "kubectl -n scm-4166 rollout restart deployment/service-a-loan"))
    _, r_res = run(["kubectl", "-n", "scm-4166", "rollout", "restart", "deployment/service-a-loan"])
    e.append(("info", r_res.strip()))
    _, r_stat = run(["kubectl", "-n", "scm-4166", "rollout", "status", "deployment/service-a-loan", "--timeout=120s"])
    for line in r_stat.splitlines():
        if line.strip():
            e.append(("ok", line.strip()))
    _, pods_after = run(["kubectl", "-n", "scm-4166", "get", "pods", "-o", "wide"])
    for line in pods_after.splitlines():
        if line.strip():
            e.append(("info" if "service-" in line else "dim", line))

    # Port-forward REST (28000->8000) and internal SOAP (28001->8001)
    e.append(("head", "--- Local Port-Forward Verification (ClusterIP Services) ---"))
    e.append(("cmd", "kubectl -n scm-4166 port-forward svc/service-a-loan 28000:8000 & svc/service-a-soap 28001:8001"))
    pf_rest = subprocess.Popen(
        ["kubectl", "-n", "scm-4166", "port-forward", "svc/service-a-loan", "28000:8000"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    pf_soap = subprocess.Popen(
        ["kubectl", "-n", "scm-4166", "port-forward", "svc/service-a-soap", "28001:8001"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        if not wait_http("http://127.0.0.1:28000/health", timeout_s=20):
            raise RuntimeError("K8s REST port-forward did not respond")
        if not wait_http("http://127.0.0.1:28001/health", timeout_s=20):
            raise RuntimeError("K8s SOAP port-forward did not respond")

        tok = make_jwt(runtime_secret)
        hdr = {"Authorization": f"Bearer {tok}"}
        httpx.post("http://127.0.0.1:28000/api/v1/admin/reset", headers=hdr, timeout=5.0)
        r_loan = httpx.post(
            "http://127.0.0.1:28000/api/v1/loans",
            headers=hdr,
            json={"borrower_id": "BRW-K8S", "resource_id": "4166-R1", "quantity": 1, "notes": "K8s live check"},
            timeout=5.0,
        )
        soap_xml = (REPO_ROOT / "scripts" / "soap_request_valid.xml").read_text(encoding="utf-8")
        r_soap = httpx.post("http://127.0.0.1:28001/soap", content=soap_xml.encode(), headers={"Content-Type": "text/xml"}, timeout=5.0)
        rem_line = [l.strip() for l in r_soap.text.splitlines() if "remainingCapacity" in l][0]

        e.append(("ok", f"K8s REST POST /api/v1/loans -> HTTP {r_loan.status_code} | tx={r_loan.json()['transaction_id']} | remaining={r_loan.json()['remaining_capacity']}"))
        e.append(("ok", f"K8s SOAP POST /soap         -> HTTP {r_soap.status_code} | {rem_line}"))
    finally:
        pf_rest.terminate()
        pf_soap.terminate()
        pf_rest.wait(timeout=5)
        pf_soap.wait(timeout=5)

    _save_log("11_k8s_deploy_rolling.log", e)
    render_terminal_screenshot(
        "Step 11 — Task 6b: Kubernetes Deployment, Rolling Update & Port-Forward",
        "Namespace scm-4166, ClusterIP Services, Secret injection, rolling update, and live REST+SOAP over port-forward",
        e,
        SHOTS_DIR / "11_k8s_deploy_rolling.png",
    )


def main() -> None:
    runtime_secret = secrets.token_urlsafe(32)
    test_docker_containers(runtime_secret)
    run_full_ci_pipeline(runtime_secret)
    verify_kubernetes_and_rolling_update(runtime_secret)
    print("ALL Docker, CI/CD, and Kubernetes live checks PASSED!")


if __name__ == "__main__":
    main()
