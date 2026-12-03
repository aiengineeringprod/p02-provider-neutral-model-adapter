from uuid import UUID

import pytest
from pydantic import ValidationError

from app.contracts import ERROR_TAXONOMY, ModelRequest
from tests.helpers import make_request


def test_defaults_are_safe_and_offline():
    request = make_request()
    assert request.provider == "fixture"
    assert request.response_format == "text"
    assert request.scenario == "none"
    assert request.max_retries == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("prompt", ""),  # empty prompt
        ("prompt", "x" * 4001),  # one over the maximum
        ("prompt", "bad\x00byte"),  # control character
        ("purpose", "tiny"),  # four characters, below minimum
        ("max_output_tokens", 0),
        ("max_output_tokens", 2049),
        ("max_output_tokens", "12"),  # strict int: no coercion from string
        ("token_budget", 255),
        ("token_budget", 16385),
        ("timeout_seconds", 0.05),
        ("timeout_seconds", 60.1),
        ("max_retries", 4),
        ("provider", "unknown-vendor"),
        ("scenario", "drop_database"),
        ("response_format", "xml"),
    ],
)
def test_rejects_out_of_contract_values(field, value):
    with pytest.raises(ValidationError):
        make_request(**{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("prompt", "x"),
        ("prompt", "x" * 4000),
        ("prompt", "line one\nline two\tindented"),
        ("purpose", "exact"),
        ("max_output_tokens", 1),
        ("max_output_tokens", 2048),
        ("token_budget", 256),
        ("token_budget", 16384),
        ("timeout_seconds", 0.1),
        ("timeout_seconds", 60),
        ("max_retries", 0),
        ("max_retries", 3),
    ],
)
def test_accepts_boundary_values(field, value):
    assert getattr(make_request(**{field: value}), field) == value


def test_extra_fields_are_rejected():
    with pytest.raises(ValidationError):
        ModelRequest(
            tenant_id="t", caller_id="c", purpose="Unit test request", prompt="hi", api_key="leak"
        )


def test_fingerprint_ignores_request_id_but_tracks_payload():
    first = make_request()
    retried = first.model_copy(update={"request_id": UUID(int=1)})
    assert first.fingerprint() == retried.fingerprint()
    assert first.fingerprint() != make_request(prompt="Another prompt entirely.").fingerprint()


def test_taxonomy_declares_thirteen_categories():
    assert len(ERROR_TAXONOMY) == 13
    assert ERROR_TAXONOMY["rate_limit"][0] is True
    assert ERROR_TAXONOMY["unknown_remote_outcome"][0] is False
    assert ERROR_TAXONOMY["authentication"][1] == 401
