"""S8 API hardening headers apply to success, errors and early responses."""

import pytest

pytest.importorskip("fastapi")

from tests.api_fixtures import build_harness  # noqa: E402


@pytest.fixture()
def harness(tmp_path):
    return build_harness(tmp_path)


@pytest.mark.parametrize(
    ("method", "path", "body", "expected"),
    [
        ("GET", "/healthz", None, 200),
        ("GET", "/missing", None, 404),
        ("POST", "/auth/google", {"id_token": "synthetic-google:R-NOBODY"}, 403),
        ("POST", "/auth/google", {"unexpected": "field"}, 422),
    ],
)
def test_api_responses_have_security_headers_and_keep_request_id(
    harness, method, path, body, expected
) -> None:
    response = harness.call(method, path, json_body=body)
    assert response.status == expected
    assert response.header("x-content-type-options") == "nosniff"
    assert response.header("cache-control") == "no-store"
    assert response.header("referrer-policy") == "no-referrer"
    assert response.header("x-request-id")
    assert response.header("strict-transport-security") is None


def test_untrusted_forwarded_proto_does_not_cause_hsts(harness) -> None:
    response = harness.call(
        "GET", "/healthz", headers={"x-forwarded-proto": "https"}
    )
    assert response.header("strict-transport-security") is None


def test_oversized_body_response_has_security_headers(harness) -> None:
    from backend.api.errors import MAX_BODY_BYTES

    response = harness.call(
        "POST",
        "/auth/google",
        json_body={"id_token": "synthetic-google:R-VOL"},
        content_length=MAX_BODY_BYTES + 1,
    )
    assert response.status == 422
    assert response.header("x-content-type-options") == "nosniff"
    assert response.header("cache-control") == "no-store"
    assert response.header("referrer-policy") == "no-referrer"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"omit_content_length": True},
        {"content_length": 10},
    ],
)
def test_an_oversized_streamed_body_without_a_truthful_length_is_refused(
    harness, kwargs
) -> None:
    """The body cap applies to actual bytes, not only the declared length."""
    import json

    from backend.api.errors import MAX_BODY_BYTES

    payload = json.dumps({"id_token": "synthetic-google:R-VOL"}).encode("utf-8")
    body = payload + b" " * (MAX_BODY_BYTES + 1 - len(payload))

    response = harness.call(
        "POST",
        "/auth/google",
        body=body,
        **kwargs,
    )

    assert response.status == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert response.header("x-content-type-options") == "nosniff"
    assert response.header("cache-control") == "no-store"
    assert response.header("referrer-policy") == "no-referrer"


def test_internal_error_response_has_security_headers(
    harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.api import handlers

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic backend failure")

    monkeypatch.setattr(handlers.auth, "sign_in_with_google", fail)
    response = harness.google_sign_in()
    assert response.status == 500
    assert response.header("x-content-type-options") == "nosniff"
    assert response.header("cache-control") == "no-store"
    assert response.header("referrer-policy") == "no-referrer"
