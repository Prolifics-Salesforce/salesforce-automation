"""Readable assertions for Salesforce REST responses."""


def errors_of(response):
    try:
        body = response.json()
    except ValueError:
        return []
    return body if isinstance(body, list) else [body]


def assert_status(response, expected, action="Request"):
    assert response.status_code == expected, (
        f"{action}: expected HTTP {expected}, got {response.status_code}: "
        f"{response.text[:400]}"
    )


def assert_sf_error(response, status, code, message_contains=None, field=None):
    """Assert a Salesforce error response (status, errorCode, message, field)."""
    assert_status(response, status, "Expected Salesforce to reject the request")
    errors = errors_of(response)
    codes = [e.get("errorCode") for e in errors]
    assert code in codes, f"Expected errorCode {code}, got {codes}: {errors}"
    error = next(e for e in errors if e.get("errorCode") == code)
    if message_contains:
        assert message_contains.lower() in (error.get("message") or "").lower(), (
            f"Expected message containing {message_contains!r}, got {error.get('message')!r}"
        )
    if field:
        assert field in (error.get("fields") or []), (
            f"Expected the error to name field {field}, got {error.get('fields')}"
        )
    return error
