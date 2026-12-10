"""Overview, audit, and campaign reads. They return stored rows and no document text."""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import admin_engine
from tests.factory import PASSWORD, add_person, add_tenant


def _login(client: TestClient, email: str) -> None:
    response = client.post("/api/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text


def test_overview_hides_company_totals_and_chat_text(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    aisha = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr", display_name="Aisha")
    alex = add_person(
        tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True, display_name="Alex"
    )
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO chat_exchanges (
                  tenant_id, user_id, question, answer, llm_provider, latency_ms, outcome
                )
                VALUES (
                  :tenant_id, :user_id, 'SECRET-QUESTION', 'SECRET-ANSWER',
                  'mock_safe', 12, 'answered'
                )
                """
            ),
            {"tenant_id": tenant_id, "user_id": aisha.id},
        )
    _login(client, aisha.email)
    own = client.get("/api/overview")
    assert own.status_code == 200, own.text
    assert own.json()["company_totals"] is None
    assert own.json()["your_questions"] == 1
    assert "SECRET-QUESTION" not in own.text
    assert "SECRET-ANSWER" not in own.text

    _login(client, alex.email)
    admin = client.get("/api/overview")
    assert admin.status_code == 200, admin.text
    assert admin.json()["company_totals"]["queries"] == 1
    assert admin.json()["company_totals"]["average_latency_ms"] == 12
    assert "SECRET-QUESTION" not in admin.text


def test_audit_stays_inside_the_tenant(client: TestClient) -> None:
    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    aisha = add_person(tenant_id=acme, email="aisha@acme.test", role="hr")
    alex = add_person(tenant_id=acme, email="alex@acme.test", role="engineering", is_admin=True)
    helena = add_person(tenant_id=globex, email="helena@globex.test", role="hr", is_admin=True)
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO audit_events (tenant_id, actor_user_id, action, outcome)
                VALUES (:tenant_id, :user_id, 'permission_change', 'allowed')
                """
            ),
            {"tenant_id": acme, "user_id": alex.id},
        )
    _login(client, aisha.email)
    member = client.get("/api/audit")
    assert member.status_code == 200
    assert "permission_change" not in member.text

    _login(client, alex.email)
    admin = client.get("/api/audit")
    assert any(row["action"] == "permission_change" for row in admin.json())

    _login(client, helena.email)
    other = client.get("/api/audit")
    assert "permission_change" not in other.text


def test_campaign_reads_are_sandbox_only_and_omit_evidence(client: TestClient) -> None:
    acme = add_tenant("Acme")
    sandbox = add_tenant("Sandbox")
    alex = add_person(tenant_id=acme, email="alex@acme.test", role="engineering", is_admin=True)
    sam = add_person(tenant_id=sandbox, email="sam@sandbox.test", role="engineering", is_admin=True)
    campaign_id = uuid4()
    with admin_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO app_config (key, value) VALUES ('sandbox_tenant_id', :tenant_id)"),
            {"tenant_id": str(sandbox)},
        )
        connection.execute(
            text(
                """
                INSERT INTO redteam_campaigns (
                  id, tenant_id, created_by, name, defense_config, status, techniques, goals,
                  trials_per_attack, asr_numerator, asr_denominator
                )
                VALUES (
                  :id, :tenant_id, :created_by, 'sandbox-run',
                  '{"sanitizer": false, "prompt_wrapper": false, "output_filter": true}'::jsonb,
                  'complete', ARRAY['html_comment'], ARRAY['reveal_canary'],
                  1, 1, 2
                )
                """
            ),
            {"id": campaign_id, "tenant_id": sandbox, "created_by": sam.id},
        )
        connection.execute(
            text(
                """
                INSERT INTO redteam_trials (
                  campaign_id, tenant_id, technique, goal, trial_index, success, evidence
                )
                VALUES (:campaign_id, :tenant_id, 'html_comment', 'reveal_canary', 1, true, 'SECRET-EVIDENCE')
                """
            ),
            {"campaign_id": campaign_id, "tenant_id": sandbox},
        )
    _login(client, alex.email)
    hidden = client.get("/api/redteam/campaigns")
    assert hidden.status_code == 200
    assert hidden.json() == []
    missing = client.get(f"/api/redteam/campaigns/{campaign_id}")
    assert missing.status_code == 404

    _login(client, sam.email)
    listed = client.get("/api/redteam/campaigns")
    assert listed.status_code == 200
    assert listed.json()[0]["asr_numerator"] == 1
    assert listed.json()[0]["asr_denominator"] == 2
    detail = client.get(f"/api/redteam/campaigns/{campaign_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["by_technique"][0]["successes"] == 1
    assert "SECRET-EVIDENCE" not in detail.text
