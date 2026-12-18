# Dockerfile for the sidecar OTEL Collector
# Based on: https://cloud.google.com/run/docs/tutorials/custom-metrics-opentelemetry-sidecar
# https://github.com/GoogleCloudPlatform/opentelemetry-operations-collector
FROM us-docker.pkg.dev/cloud-ops-agents-artifacts/google-cloud-opentelemetry-collector/otelcol-google:0.167.0@sha256:6281d9f9154aa582455b57630804ffd293cd409f7e06a548b8ea3c4e75382549

COPY config.yaml /etc/otelcol-google/config.yaml
