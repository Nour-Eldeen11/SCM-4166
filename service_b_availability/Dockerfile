FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GRPC_PORT=50051 \
    ASSIGNMENT_CONFIG_PATH=/app/assignment-config.json

WORKDIR /app

# Create non-root runtime user
RUN useradd --create-home --shell /bin/bash appuser

COPY service_b_availability/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY assignment-config.json /app/assignment-config.json
COPY proto /app/proto
COPY service_b_availability /app/service_b_availability

# Compile proto3 contract into typed Python gRPC stubs
RUN python -m grpc_tools.protoc \
    -I/app/proto \
    --python_out=/app/service_b_availability \
    --grpc_python_out=/app/service_b_availability \
    /app/proto/availability.proto

RUN chown -R appuser:appuser /app
USER appuser

EXPOSE 50051

CMD ["python", "/app/service_b_availability/server.py"]
