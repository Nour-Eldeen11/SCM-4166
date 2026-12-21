# SCM-4166 — Library: Loan / Copy Availability Microservices

Practical Assignment for **Software Configuration Management** (Dr. Youssef Senousy | Lectures 4, 5, and 6).

## 1. Student & Assignment Configuration

| Field | Value |
|---|---|
| **Student ID** | `2124165` |
| **Last Digit** | `5` → **Library: Loan / Copy availability** |
| **Assignment Number (`N`)** | Last 4 digits + 1 = `4165 + 1` = **`4166`** |
| **Kubernetes Namespace** | `scm-4166` |
| **Business Rule** | A borrower may hold no more than **3 active copies** across all titles. |
| **Initial Resources** | `4166-R1`: `4186` (*Clean Architecture*), `4166-R2`: `4191` (*Software Configuration Management*), `4166-R3`: `4196` (*Designing Data-Intensive Applications*) |
| **Service A Image** | `scm-4166-loan-service:v1.0.0` (REST, OpenAPI, WebSocket, internal SOAP 1.1) |
| **Service B Image** | `scm-4166-availability-service:v1.0.0` (internal gRPC) |

All personalised configuration is stored in [`assignment-config.json`](assignment-config.json).

## 2. Architecture

```text
[Client / Browser / curl / WS Client]
          │  HTTP/1.1 + JWT (8000) / WS + JWT (8000)
          ▼
┌──────────────────────────────────────────┐
│ Service A: Loan Service                  │
│  • REST CRUD + OpenAPI (/docs)    :8000  │
│  • WebSocket (/ws/availability)   :8000  │
│  • SOAP 1.1 + WSDL (/soap?wsdl)   :8001  │  (internal ClusterIP only)
└──────────────────────────────────────────┘
          │  gRPC / proto3 (50051, internal ClusterIP only)
          ▼
┌──────────────────────────────────────────┐
│ Service B: Copy Availability Service     │
│  • Thread-safe atomic in-memory store    │
│  • Reserve / Adjust / Release / Reset    │
└──────────────────────────────────────────┘
```

## 3. Dependency Versions (Python 3.12)

- `fastapi==0.115.6`
- `uvicorn==0.32.1`
- `pydantic==2.10.3`
- `grpcio==1.68.1`, `grpcio-tools==1.68.1`, `protobuf==5.29.1`
- `PyJWT==2.10.1`
- `lxml==5.3.0`
- `websockets==14.1`
- `httpx==0.28.1`
- `pytest==8.3.4`, `pytest-asyncio==0.24.0`

## 4. Repository Layout

- `assignment-config.json` — Personalised assignment metadata and initial capacities
- `proto/availability.proto` — `proto3` contract for Service B
- `service_b_availability/` — gRPC server, atomic store, Dockerfile, requirements
- `service_a_loan/` — FastAPI REST + OpenAPI (`openapi.json`), WebSocket manager, JWT auth, internal SOAP 1.1 server + `soap/availability.wsdl`, Dockerfile, requirements
- `k8s/` — Namespace, ConfigMap, `secret.yaml.example`, Deployments, and ClusterIP Services
- `ci/` — `Jenkinsfile`, `build_test_deploy.ps1`, and `build_test_deploy.sh`
- `scripts/` — `generate_token.py`, `soap_client.py`, `ws_client.py`, and sample SOAP XML requests
- `tests/test_suite.py` — End-to-end automated pytest suite
- `evidence/` — Labelled execution logs and verification screenshots

## 5. Setup & Running Locally

### Generate gRPC Stubs
```powershell
python -m grpc_tools.protoc -I proto --python_out=service_b_availability --grpc_python_out=service_b_availability proto/availability.proto
python -m grpc_tools.protoc -I proto --python_out=service_a_loan --grpc_python_out=service_a_loan proto/availability.proto
```

### Start Service B (gRPC)
```powershell
python service_b_availability/server.py
```

### Start Service A (REST + WS on `8000`, internal SOAP on `8001`)
```powershell
$env:JWT_SECRET = "<your-runtime-secret>"   # Never commit secrets to Git
$env:GRPC_TARGET = "127.0.0.1:50051"
python service_a_loan/main.py
```

### Generate JWT Tokens
```powershell
$env:JWT_SECRET = "<your-runtime-secret>"
$ADMIN_TOKEN = python scripts/generate_token.py --sub admin-1 --role admin
$USER_TOKEN  = python scripts/generate_token.py --sub member-1 --role user
$EXP_TOKEN   = python scripts/generate_token.py --sub member-1 --role user --minutes -10
$BAD_TOKEN   = python scripts/generate_token.py --sub member-1 --role user --bad-signature
```

## 6. Testing & Verification Clients

### Automated Test Suite
```powershell
pytest -v --tb=short tests/test_suite.py
```

### SOAP 1.1 Client & WSDL
```powershell
curl http://127.0.0.1:8001/soap?wsdl
python scripts/soap_client.py --resource 4166-R1
python scripts/soap_client.py --resource 9999-INVALID
```

### WebSocket Console Client
```powershell
python scripts/ws_client.py --resource 4166-R1 --token $USER_TOKEN --events 3
```

### OpenAPI / Swagger UI
Open `http://127.0.0.1:8000/docs` while Service A is running.

## 7. Docker, Kubernetes & CI/CD

### Build & Run Docker Containers
```powershell
docker network create scm-4166-net
docker build -f service_b_availability/Dockerfile -t scm-4166-availability-service:v1.0.0 .
docker build -f service_a_loan/Dockerfile -t scm-4166-loan-service:v1.0.0 .

docker run -d --name svc-b --network scm-4166-net scm-4166-availability-service:v1.0.0
docker run -d --name svc-a --network scm-4166-net -p 127.0.0.1:8000:8000 -p 127.0.0.1:8001:8001 `
  -e GRPC_TARGET=svc-b:50051 -e JWT_SECRET="$env:JWT_SECRET" scm-4166-loan-service:v1.0.0
```

### Kubernetes (`docker-desktop` or `kind` + `kubectl`)
On this workstation, deployment was executed and verified against Docker Desktop's built-in Kubernetes context (`docker-desktop`, which shares local Docker images directly without `kind load`). If using `kind` instead:
```powershell
kind create cluster --name scm-4166
kind load docker-image scm-4166-availability-service:v1.0.0 --name scm-4166
kind load docker-image scm-4166-loan-service:v1.0.0 --name scm-4166
```
Deploy manifests and runtime Secret:
```powershell
kubectl apply -f k8s/namespace.yaml
kubectl -n scm-4166 create secret generic scm-4166-secrets --from-literal=JWT_SECRET="$env:JWT_SECRET"
kubectl apply -f k8s/configmap.yaml -f k8s/service-b-deployment.yaml -f k8s/service-b-service.yaml -f k8s/service-a-deployment.yaml -f k8s/service-a-service.yaml

# Local port-forwarding (SOAP & gRPC remain internal ClusterIP services)
kubectl -n scm-4166 port-forward svc/service-a-loan 8000:8000
kubectl -n scm-4166 port-forward svc/service-a-soap 8001:8001
kubectl -n scm-4166 port-forward svc/service-b-availability 50051:50051

# Rolling update demonstration
kubectl -n scm-4166 rollout restart deployment/service-a-loan
kubectl -n scm-4166 rollout status deployment/service-a-loan
```

### Automated Pipeline
- **PowerShell (executed & verified locally):** `.\ci\build_test_deploy.ps1 -Version v1.0.0` (pass `-SkipDockerDeploy` to run validation, proto generation, and tests only; supports both `docker-desktop` and `kind` contexts).
- **Bash (provided for Linux/macOS/WSL):** `JWT_SECRET="<secret>" ./ci/build_test_deploy.sh v1.0.0`
- **Jenkins (provided for Jenkins servers, not run locally):** [`ci/Jenkinsfile`](ci/Jenkinsfile)

## 8. Sources, Evidence & AI Disclosure
- **Frameworks & Libraries:** All application code, contracts, manifests, tests, and scripts use standard open-source packages listed in Section 3 (FastAPI, Uvicorn, Pydantic, gRPC, PyJWT, lxml, websockets, httpx, pytest, ReportLab, Pillow). No external sample project code was copied.
- **Evidence Artifacts:** `evidence/screenshots/02_swagger_ui.png` is a real headless browser screenshot of `/docs`; `01` and `03`–`12` are terminal-style output captures rendered by script (`scripts/capture_evidence.py`, `scripts/capture_ci_and_k8s.py`, `scripts/capture_docker_k8s_live.py`) from real live execution logs saved in `evidence/*.log`.
- **AI Assistance Disclosure:** An AI coding assistant (Antigravity / Gemini) was used to help scaffold, test, document, and package the implementation for Student ID `2124165`, with all tests, containers, and Kubernetes deployments executed and verified locally on this workstation.
