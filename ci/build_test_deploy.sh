#!/usr/bin/env bash
set -euo pipefail

# Local automated Build / Test / Deploy script for SCM-4166 (Linux/macOS/WSL).
VERSION="${1:-v1.0.0}"
KIND_CLUSTER="${KIND_CLUSTER:-scm-4166}"
NAMESPACE="scm-4166"
COMMIT="$(git rev-parse --short HEAD)"
IMAGE_TAG="${VERSION}-${COMMIT}"
SERVICE_B_IMG="scm-4166-availability-service:${IMAGE_TAG}"
SERVICE_A_IMG="scm-4166-loan-service:${IMAGE_TAG}"

echo "[1/6] Validate assignment-config.json"
python3 -c "import json; c=json.load(open('assignment-config.json')); assert c['assignment_number']==4166; print('OK:', c['project_name'])"

echo "[2/6] Generate protobuf stubs"
python3 -m grpc_tools.protoc -I proto --python_out=service_b_availability --grpc_python_out=service_b_availability proto/availability.proto
python3 -m grpc_tools.protoc -I proto --python_out=service_a_loan --grpc_python_out=service_a_loan proto/availability.proto

echo "[3/6] Run automated tests (stop on failure)"
pytest -v --tb=short tests/test_suite.py

echo "[4/6] Build Docker images"
docker build -f service_b_availability/Dockerfile -t "${SERVICE_B_IMG}" .
docker build -f service_a_loan/Dockerfile -t "${SERVICE_A_IMG}" .

echo "[5/6] Load images into kind cluster '${KIND_CLUSTER}'"
kind load docker-image "${SERVICE_B_IMG}" --name "${KIND_CLUSTER}"
kind load docker-image "${SERVICE_A_IMG}" --name "${KIND_CLUSTER}"

echo "[6/6] Deploy to Kubernetes namespace '${NAMESPACE}'"
: "${JWT_SECRET:?Set JWT_SECRET at runtime before deploying}"
kubectl apply -f k8s/namespace.yaml
kubectl -n "${NAMESPACE}" create secret generic scm-4166-secrets \
  --from-literal=JWT_SECRET="${JWT_SECRET}" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f k8s/configmap.yaml \
  -f k8s/service-b-deployment.yaml -f k8s/service-b-service.yaml \
  -f k8s/service-a-deployment.yaml -f k8s/service-a-service.yaml
kubectl -n "${NAMESPACE}" set image deployment/service-b-availability availability-service="${SERVICE_B_IMG}"
kubectl -n "${NAMESPACE}" set image deployment/service-a-loan loan-service="${SERVICE_A_IMG}"
kubectl -n "${NAMESPACE}" rollout status deployment/service-b-availability --timeout=120s
kubectl -n "${NAMESPACE}" rollout status deployment/service-a-loan --timeout=120s

echo "SUCCESS: Deployed commit ${COMMIT} (${SERVICE_A_IMG}, ${SERVICE_B_IMG})"
