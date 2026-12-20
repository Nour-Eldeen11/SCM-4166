FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REST_PORT=8000 \
    SOAP_PORT=8001 \
    GRPC_TARGET=service-b-availability:50051 \
    ASSIGNMENT_CONFIG_PATH=/app/assignment-config.json \
    WSDL_PATH=/app/service_a_loan/soap/availability.wsdl

WORKDIR /app

# Create non-root runtime user
RUN useradd --create-home --shell /bin/bash appuser

COPY service_a_loan/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && pip install --no-cache-dir grpcio-tools==1.68.1

COPY assignment-config.json /app/assignment-config.json
COPY proto /app/proto
COPY service_a_loan /app/service_a_loan

# Generate typed gRPC client stub from proto3 contract
RUN python -m grpc_tools.protoc \
    -I/app/proto \
    --python_out=/app/service_a_loan \
    --grpc_python_out=/app/service_a_loan \
    /app/proto/availability.proto

RUN chown -R appuser:appuser /app
USER appuser

# Port 8000: REST + OpenAPI + WebSocket (external)
# Port 8001: SOAP 1.1 + WSDL (internal only; ClusterIP in Kubernetes)
EXPOSE 8000 8001

CMD ["python", "/app/service_a_loan/main.py"]
