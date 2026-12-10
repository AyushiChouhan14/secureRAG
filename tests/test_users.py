"""Admins manage their own company. They cannot move a person into another company."""

from fastapi.testclient import TestClient

from tests.factory import PASSWORD, add_person, add_tenant


def _admin_client(client: TestClient, email: str) -> str:
    response = client.post("/api/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def test_client_tenant_id_is_ignored_when_creating_a_user(client: TestClient) -> None:
    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    admin = add_person(tenant_id=acme, email="alex@acme.test", role="engineering", is_admin=True, display_name="Alex")
    csrf = _admin_client(client, admin.email)
    created = client.post(
        "/api/users",
        json={
            "email": "new@acme.test",
            "display_name": "New Person",
            "password": "another-good-password",
            "role": "hr",
            "tenant_id": str(globex),
            "is_admin": False,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201, created.text
    assert created.json()["tenant_id"] == str(acme)
    assert "$2" not in created.text
    assert "another-good-password" not in created.text

    listed = client.get("/api/users")
    emails = {row["email"] for row in listed.json()}
    assert "new@acme.test" in emails
    assert all(row["tenant_id"] == str(acme) for row in listed.json())


def test_non_admin_cannot_list_or_create_users(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    member = add_person(tenant_id=tenant_id, email="rahul@acme.test", role="engineering")
    client.post("/api/login", json={"email": member.email, "password": PASSWORD})
    assert client.get("/api/users").status_code == 403
    denied = client.post(
        "/api/users",
        json={
            "email": "x@acme.test",
            "display_name": "X",
            "password": "another-good-password",
            "role": "hr",
        },
        headers={"X-CSRF-Token": "not-the-token"},
    )
    assert denied.status_code in {403, 401}


def test_cannot_change_own_role_and_cannot_remove_the_last_admin(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    alex = add_person(
        tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True, display_name="Alex"
    )
    aisha = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr", display_name="Aisha")
    csrf = _admin_client(client, alex.email)

    own = client.put(
        f"/api/users/{alex.id}/role",
        json={"role": "hr"},
        headers={"X-CSRF-Token": csrf},
    )
    assert own.status_code == 403

    demote = client.put(
        f"/api/users/{alex.id}/role",
        json={"role": "engineering", "is_admin": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert demote.status_code == 403

    deactivate = client.put(
        f"/api/users/{alex.id}/active",
        json={"is_active": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert deactivate.status_code == 409

    # A second admin exists, so Aisha can be given the flag and Alex can then step down.
    promoted = client.put(
        f"/api/users/{aisha.id}/role",
        json={"role": "hr", "is_admin": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert promoted.status_code == 200, promoted.text
    stepped_down = client.put(
        f"/api/users/{aisha.id}/role",
        json={"role": "finance", "is_admin": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert stepped_down.status_code == 200
    assert stepped_down.json()["role"] == "finance"
    assert stepped_down.json()["is_admin"] is False


def test_user_list_does_not_contain_password_hashes(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    admin = add_person(tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True)
    _admin_client(client, admin.email)
    listed = client.get("/api/users")
    assert listed.status_code == 200
    assert "password" not in listed.text
    assert "$2" not in listed.text
