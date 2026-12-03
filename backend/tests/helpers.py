from app.contracts import ModelRequest


def make_request(**changes) -> ModelRequest:
    values = {
        "tenant_id": "tenant-a",
        "caller_id": "engineer",
        "purpose": "Unit test request",
        "prompt": "Explain bounded retries in one sentence.",
    }
    values.update(changes)
    return ModelRequest(**values)
