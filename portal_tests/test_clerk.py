"""Clerk sign-in: token checks, roles, and how it sits beside passwords."""

import base64
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.requests import Request

from backend import auth, clerk

FAPI = "example-app-12.clerk.accounts.dev"
PK = "pk_test_" + base64.b64encode(f"{FAPI}$".encode()).decode().rstrip("=")
SITE = "testhub.example.com"
USER = "user_2abcDEFghiJKLmno"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _Signing:
    def __init__(self, key):
        self.key = key


class _Jwks:
    def get_signing_key_from_jwt(self, token):
        return _Signing(KEY.public_key())


def _token(key=KEY, alg="RS256", **over):
    now = int(time.time())
    claims = {"iss": f"https://{FAPI}", "sub": USER, "iat": now, "nbf": now, "exp": now + 60,
              "azp": f"https://{SITE}", "sid": "sess_1"}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key if alg == "RS256" else "secret", algorithm=alg)


def _request(token=None, cookie=None, host=SITE):
    headers = [(b"host", host.encode())]
    if token:
        headers.append((b"x-clerk-token", token.encode()))
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "query_string": b""})


USERS = {}


@pytest.fixture(autouse=True)
def clerk_env(monkeypatch):
    for name in ("PORTAL_PASSWORD", "ADMIN_PASSWORD", "PORTAL_SECRET", "CLERK_ADMIN_EMAILS",
                 "CLERK_ALLOWED_DOMAINS", "CLERK_AUTHORIZED_PARTIES", "VITE_CLERK_PUBLISHABLE_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLERK_PUBLISHABLE_KEY", PK)
    monkeypatch.setenv("CLERK_SECRET_KEY", "sk_test_unit")
    monkeypatch.setattr(clerk, "_jwk_client", lambda: _Jwks())
    monkeypatch.setattr(clerk, "_fetch_user", lambda uid: USERS.get(uid))
    clerk._users.clear()
    USERS.clear()
    USERS[USER] = {"id": USER, "first_name": "Priya", "last_name": "Rao",
                   "primary_email_address_id": "e1",
                   "email_addresses": [{"id": "e1", "email_address": "Priya@Prolifics.com"}],
                   "public_metadata": {}}
    yield


def test_frontend_api_comes_from_the_publishable_key():
    assert clerk.frontend_api() == FAPI and clerk.enabled()


def test_both_keys_are_needed(monkeypatch):
    monkeypatch.delenv("CLERK_SECRET_KEY")
    assert not clerk.enabled() and not auth.is_enabled()


def test_signed_in_user_is_a_member_with_name_and_email():
    req = _request(_token())
    assert auth.request_role(req) == "member"
    assert auth.request_name(req) == "Priya Rao" and auth.request_email(req) == "priya@prolifics.com"
    assert auth.is_authenticated(req) and not auth.can_manage(req)


def test_admin_comes_from_clerk_public_metadata():
    USERS[USER]["public_metadata"] = {"role": "admin"}
    req = _request(_token())
    assert auth.request_role(req) == "admin" and auth.can_manage(req)


def test_admin_emails_bootstrap(monkeypatch):
    monkeypatch.setenv("CLERK_ADMIN_EMAILS", "someone@x.com, priya@prolifics.com")
    assert auth.request_role(_request(_token())) == "admin"


def test_clerk_session_cookie_also_works():
    assert auth.request_role(_request(cookie=f"__session={_token()}")) == "member"


@pytest.mark.parametrize("bad", [
    lambda: _token(exp=int(time.time()) - 120),                  # expired
    lambda: _token(iss="https://evil.clerk.accounts.dev"),       # other Clerk app
    lambda: _token(azp="https://evil.example.com"),              # token from another site
    lambda: _token(key=OTHER_KEY),                               # not signed by Clerk
    lambda: _token(alg="HS256"),                                 # algorithm swap
    lambda: _token(sub=None),                                    # no user
    lambda: _token(sts="pending"),
    lambda: "not-a-token",
])
def test_invalid_tokens_get_nobody_in(bad):
    req = _request(bad())
    assert auth.request_role(req) is None and not auth.is_authenticated(req)


def test_authorized_parties_setting(monkeypatch):
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", "https://testhub.prolifics.com")
    assert auth.request_role(_request(_token(azp="https://testhub.prolifics.com"), host="internal")) == "member"
    assert auth.request_role(_request(_token())) is None


def test_removed_banned_or_disabled_users_are_refused():
    USERS[USER]["banned"] = True
    assert auth.request_role(_request(_token())) is None
    clerk._users.clear(); USERS[USER]["banned"] = False
    USERS[USER]["public_metadata"] = {"role": "none"}
    assert auth.request_role(_request(_token())) is None
    clerk._users.clear(); USERS.clear()
    assert auth.request_role(_request(_token())) is None


def test_allowed_domains(monkeypatch):
    monkeypatch.setenv("CLERK_ALLOWED_DOMAINS", "example.org")
    assert auth.request_role(_request(_token())) is None
    monkeypatch.setenv("CLERK_ALLOWED_DOMAINS", "example.org,prolifics.com")
    assert auth.request_role(_request(_token())) == "member"


def test_user_details_are_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(clerk, "_fetch_user", lambda uid: calls.append(uid) or USERS.get(uid))
    for _ in range(3):
        auth.request_role(_request(_token()))
    assert calls == [USER]


def test_clerk_unreachable_keeps_last_known_role(monkeypatch):
    USERS[USER]["public_metadata"] = {"role": "admin"}
    assert auth.request_role(_request(_token())) == "admin"
    clerk._users[USER] = (0, clerk._users[USER][1])          # cache expired

    def down(uid):
        raise ConnectionError("clerk down")
    monkeypatch.setattr(clerk, "_fetch_user", down)
    assert auth.request_role(_request(_token())) == "admin"


def test_password_cookie_cannot_be_forged_when_passwords_are_removed():
    forged = auth.create_token("admin", "x")   # signed with the empty-password key
    req = _request(cookie=f"{auth.COOKIE_NAME}={forged}")
    assert auth.request_role(req) is None and not auth.can_manage(req)


def test_passwords_keep_working_alongside_clerk(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "unit-admin")
    assert auth.role_for_password("unit-admin") == "admin" and auth.password_login_enabled()
    cookie = auth.create_token("admin", "Sam")
    req = _request(cookie=f"{auth.COOKIE_NAME}={cookie}")
    assert auth.request_role(req) == "admin" and auth.request_name(req) == "Sam"


def test_api_tokens_still_never_manage(monkeypatch):
    USERS[USER]["public_metadata"] = {"role": "admin"}
    req = Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": [
        (b"host", SITE.encode()), (b"x-clerk-token", _token().encode()), (b"authorization", b"Bearer sfth_x")]})
    assert not auth.can_manage(req)


def test_session_tells_the_browser_how_to_sign_in():
    from backend import main
    data = main._session(_request(_token()))
    assert data["clerk_publishable_key"] == PK and data["authenticated"] and data["role"] == "member"
    assert data["email"] == "priya@prolifics.com" and data["password_login"] is False
    anon = main._session(_request())
    assert anon["auth_enabled"] and not anon["authenticated"] and anon["clerk_publishable_key"] == PK


def test_test_processes_never_get_clerk_keys():
    from backend import catalog
    env = catalog.child_env()
    assert not any(k.startswith("CLERK_") for k in env)
