import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Histogram

tracer = trace.get_tracer("p02-model-adapter", "1.0.0")
invocations = Counter("p02_invocations", "Terminal invocation outcomes", ["provider", "status"])
attempts = Counter("p02_attempts", "Provider attempts by outcome", ["provider", "outcome"])
retries = Counter("p02_retries", "Attempts that were scheduled for retry", ["provider", "category"])
tokens = Counter("p02_tokens", "Tokens charged to the budget", ["provider"])
latency = Histogram(
    "p02_invocation_duration_seconds",
    "End-to-end invocation latency, including retries and backoff",
    ["provider"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
)


def configure_tracing():
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    provider = TracerProvider(resource=Resource.create({"service.name": "p02-model-adapter"}))
    trace.set_tracer_provider(provider)
    if not endpoint:
        return provider
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    return provider
