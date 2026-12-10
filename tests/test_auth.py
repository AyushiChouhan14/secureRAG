"""Login, logout, and the rule that the browser does not get to name its role."""

import jwt
from fastapi.testclient import TestClient

from app.auth.tokens import decode_session_token
from tests.factory import PASSWORD, add_person, add_tenant


def _login(client: TestClient, email: str, **extra: str) -> tuple[str, dict]:
    body = {"email": email, "password": PASSWORD, **extra}
    response = client.post("/api/login", json=body)
    assert response.status_code == 200, response.text
    payload = response.json()
    return payload["csrf_token"], payload["user"]


def test_login_me_and_logout_round_trip(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    person = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr", display_name="Aisha")

    response = client.post(
        "/api/login",
        json={
            "email": person.email,
            "password": PASSWORD,
            "role": "finance",
            "tenant_id": "22222222-2222-4222-8222-222222222222",
        },
    )
    assert response.status_code == 200, response.text
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(item for item in cookies if item.startswith("securerag_session="))
    csrf_cookie = next(item for item in cookies if item.startswith("csrf_token="))
    assert "httponly" in session_cookie.lower()
    assert "samesite=lax" in session_cookie.lower()
    assert "httponly" not in csrf_cookie.lower()

    token = client.cookies["securerag_session"]
    claims = jwt.decode(token, options={"verify_signature": False})
    assert set(claims) <= {"sub", "jti", "iat", "exp"}
    assert "role" not in claims
    assert "tenant_id" not in claims
    decode_session_token(token)

    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["role"] == "hr"
    assert me.json()["tenant_id"] == str(tenant_id)
    assert me.json()["email"] == person.email
    assert "password" not in me.text
    assert "$2" not in me.text

    csrf = response.json()["csrf_token"]
    missing = client.post("/api/logout")
    assert missing.status_code == 403

    logged_out = client.post("/api/logout", headers={"X-CSRF-Token": csrf})
    assert logged_out.status_code == 200
    assert client.get("/api/me").status_code == 401


def test_unknown_email_and_wrong_password_look_the_same(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr")
    wrong = client.post("/api/login", json={"email": "aisha@acme.test", "password": "not-the-password"})
    missing = client.post("/api/login", json={"email": "nobody@acme.test", "password": PASSWORD})
    assert wrong.status_code == 401
    assert missing.status_code == 401
    assert wrong.json()["detail"] == missing.json()["detail"]


def test_inactive_user_cannot_log_in(client: TestClient) -> None:
    from sqlalchemy import text

    from tests.conftest import admin_engine

    tenant_id = add_tenant("Acme")
    person = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr")
    with admin_engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET is_active = false WHERE id = :id"),
            {"id": person.id},
        )
    response = client.post("/api/login", json={"email": person.email, "password": PASSWORD})
    assert response.status_code == 401


def test_deactivated_session_stops_working(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    admin = add_person(
        tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True, display_name="Alex"
    )
    member = add_person(tenant_id=tenant_id, email="rahul@acme.test", role="engineering", display_name="Rahul")
    member_csrf, _member_user = _login(client, member.email)
    assert client.get("/api/me").json()["email"] == member.email

    # A second client keeps the member's cookies. This client becomes the admin.
    member_cookies = dict(client.cookies)
    client.cookies.clear()
    admin_csrf, _admin_user = _login(client, admin.email)
    turned_off = client.put(
        f"/api/users/{member.id}/active",
        json={"is_active": False},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert turned_off.status_code == 200, turned_off.text

    client.cookies.clear()
    for name, value in member_cookies.items():
        client.cookies.set(name, value)
    denied = client.post("/api/logout", headers={"X-CSRF-Token": member_csrf})
    assert denied.status_code == 401


def test_health_is_ok_and_has_no_secrets(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "password" not in response.text
    assert "secret" not in response.text.lower()
