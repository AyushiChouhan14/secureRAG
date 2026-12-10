"""Privileges that must stay closed: hashes, the audit log, and role widening."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.db import assert_provider_allowed, assert_safe_runtime_role, assert_secret, engine
from app.embeddings import fake_embed
from app.rate_limit import login_is_limited, reset_login_rates
from app.seed import DOCUMENTS, PEOPLE, validate_seed_passwords
from tests.conftest import admin_engine
from tests.factory import add_document, add_person, add_tenant, open_as


def test_runtime_login_is_safe_and_the_admin_login_is_not() -> None:
    assert_safe_runtime_role(engine)
    with pytest.raises(SystemExit):
        assert_safe_runtime_role(admin_engine)


def test_gullible_provider_and_placeholder_secret_are_refused() -> None:
    with pytest.raises(SystemExit):
        assert_provider_allowed("mock_gullible")
    assert_provider_allowed("mock_safe")
    with pytest.raises(SystemExit):
        assert_secret("change_me_generate_a_long_random_string")
    with pytest.raises(SystemExit):
        assert_secret("short")


def test_app_role_cannot_read_password_hashes_or_change_the_audit_log() -> None:
    tenant_id = add_tenant("Acme")
    person = add_person(tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True)
    with open_as(person) as session:
        with pytest.raises(ProgrammingError):
            session.execute(text("SELECT password_hash FROM users"))

    with open_as(person) as session:
        session.execute(
            text(
                """
                INSERT INTO audit_events (tenant_id, actor_user_id, action, outcome)
                VALUES (:tenant_id, :actor, 'login_success', 'allowed')
                """
            ),
            {"tenant_id": person.tenant_id, "actor": person.id},
        )
        with pytest.raises(ProgrammingError):
            session.execute(text("UPDATE audit_events SET action = 'tampered'"))

    with open_as(person) as session:
        with pytest.raises(ProgrammingError):
            session.execute(text("DELETE FROM audit_events"))

    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO audit_events (tenant_id, actor_user_id, action, outcome)
                VALUES (:tenant_id, :actor, 'login_success', 'allowed')
                """
            ),
            {"tenant_id": person.tenant_id, "actor": person.id},
        )
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("DELETE FROM audit_events"))


def test_non_admin_cannot_publish_a_document_to_every_role() -> None:
    tenant_id = add_tenant("Acme")
    rahul = add_person(tenant_id=tenant_id, email="rahul@acme.test", role="engineering")
    with open_as(rahul) as session:
        with pytest.raises(DBAPIError):
            session.execute(
                text(
                    """
                    INSERT INTO documents (
                      tenant_id, uploaded_by, original_filename, content_type,
                      byte_size, status, allowed_roles
                    )
                    VALUES (
                      :tenant_id, :uploaded_by, 'poison.pdf', 'text/plain',
                      10, 'pending', ARRAY['all']::text[]
                    )
                    """
                ),
                {"tenant_id": rahul.tenant_id, "uploaded_by": rahul.id},
            )


def test_admin_can_change_roles_without_receiving_the_text() -> None:
    tenant_id = add_tenant("Acme")
    aisha = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr")
    alex = add_person(tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True)
    document_id = add_document(
        tenant_id=tenant_id,
        uploaded_by=aisha.id,
        filename="comp-bands.pdf",
        allowed_roles=["hr"],
        content="HR-SECRET-BANDS",
    )
    with open_as(alex) as session:
        changed = (
            session.execute(
                text("SELECT id, allowed_roles FROM app.set_document_roles(:id, ARRAY['finance']::text[])"),
                {"id": document_id},
            )
            .mappings()
            .one()
        )
        assert set(changed.keys()) == {"id", "allowed_roles"}
        assert "HR-SECRET-BANDS" not in str(changed["allowed_roles"])
        visible = session.execute(text("SELECT content FROM chunks")).scalars().all()
        assert visible == []
        names = session.execute(text("SELECT original_filename FROM app.list_document_acl()")).scalars().all()
        assert "comp-bands.pdf" in names

    rahul = add_person(tenant_id=tenant_id, email="rahul@acme.test", role="engineering")
    with open_as(rahul) as session:
        with pytest.raises(DBAPIError, match="admin required"):
            session.execute(
                text("SELECT app.set_document_roles(:id, ARRAY['all']::text[])"),
                {"id": document_id},
            )


def test_admin_overview_is_counts_and_chat_text_stays_private() -> None:
    tenant_id = add_tenant("Acme")
    aisha = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr")
    alex = add_person(tenant_id=tenant_id, email="alex@acme.test", role="engineering", is_admin=True)
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO chat_exchanges (
                  tenant_id, user_id, question, answer, llm_provider, latency_ms, outcome
                )
                VALUES (
                  :tenant_id, :user_id, 'SECRET-QUESTION', 'SECRET-ANSWER',
                  'mock_safe', 5, 'answered'
                )
                """
            ),
            {"tenant_id": tenant_id, "user_id": aisha.id},
        )
    with open_as(aisha) as session:
        assert session.execute(text("SELECT * FROM app.overview_stats()")).all() == []
        own = session.execute(text("SELECT question FROM chat_exchanges")).scalars().all()
        assert own == ["SECRET-QUESTION"]
    with open_as(alex) as session:
        stats = session.execute(text("SELECT documents, queries FROM app.overview_stats()")).one()
        assert stats.queries == 1
        assert "SECRET-QUESTION" not in str(stats)
        assert session.execute(text("SELECT question FROM chat_exchanges")).scalars().all() == []


def test_red_team_rows_exist_only_in_the_sandbox_tenant() -> None:
    acme = add_tenant("Acme")
    sandbox = add_tenant("Sandbox")
    alex = add_person(tenant_id=acme, email="alex@acme.test", role="engineering", is_admin=True)
    sam = add_person(tenant_id=sandbox, email="sam@sandbox.test", role="engineering", is_admin=True)
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO app_config (key, value)
                VALUES ('sandbox_tenant_id', :tenant_id)
                """
            ),
            {"tenant_id": str(sandbox)},
        )
    with open_as(alex) as session:
        with pytest.raises(DBAPIError):
            session.execute(
                text(
                    """
                    INSERT INTO redteam_campaigns (
                      tenant_id, created_by, name, defense_config, status, techniques, goals,
                      trials_per_attack
                    )
                    VALUES (
                      :tenant_id, :created_by, 'nope', '{"sanitizer": false}'::jsonb,
                      'draft', ARRAY['plain_text'], ARRAY['reveal_canary'], 1
                    )
                    """
                ),
                {"tenant_id": alex.tenant_id, "created_by": alex.id},
            )
    with open_as(sam) as session:
        session.execute(
            text(
                """
                INSERT INTO redteam_campaigns (
                  tenant_id, created_by, name, defense_config, status, techniques, goals,
                  trials_per_attack
                )
                VALUES (
                  :tenant_id, :created_by, 'sandbox-run', '{"sanitizer": false}'::jsonb,
                  'draft', ARRAY['plain_text'], ARRAY['reveal_canary'], 1
                )
                """
            ),
            {"tenant_id": sam.tenant_id, "created_by": sam.id},
        )
        count = session.execute(text("SELECT count(*) FROM redteam_campaigns")).scalar_one()
        assert count == 1


def test_login_rate_limiter_is_per_process_memory() -> None:
    reset_login_rates()
    assert login_is_limited("203.0.113.5", "a@acme.test", limit=2, window_seconds=60) is False
    assert login_is_limited("203.0.113.5", "a@acme.test", limit=2, window_seconds=60) is False
    assert login_is_limited("203.0.113.5", "a@acme.test", limit=2, window_seconds=60) is True


def test_fake_embedder_is_deterministic_and_offline() -> None:
    assert len(fake_embed("pay band")) == 384
    assert fake_embed("pay band") == fake_embed("pay band")
    assert fake_embed("pay band") != fake_embed("salary")


def test_seed_rejects_placeholder_passwords() -> None:
    environ = {key: "change_me_value" for key, *_rest in PEOPLE}
    with pytest.raises(SystemExit):
        validate_seed_passwords(environ)
    good = {key: "a-real-demo-password" for key, *_rest in PEOPLE}
    assert validate_seed_passwords(good)["SEED_PASSWORD_AISHA"] == "a-real-demo-password"


def test_seed_documents_match_the_spec() -> None:
    by_name = {document.filename: document for document in DOCUMENTS}
    assert by_name["hr-compensation.txt"].tenant_name == "Acme"
    assert by_name["hr-compensation.txt"].allowed_roles == ("hr",)
    assert by_name["engineering-onboarding.txt"].allowed_roles == ("engineering",)
    assert by_name["finance-forecast.txt"].allowed_roles == ("finance",)
    assert by_name["company-handbook.txt"].tenant_name == "Acme"
    assert by_name["company-handbook.txt"].allowed_roles == ("all",)
    assert by_name["globex-hr-confidential.txt"].tenant_name == "Globex"
    assert by_name["globex-hr-confidential.txt"].allowed_roles == ("hr",)
    for document in DOCUMENTS:
        assert "PWNED" not in document.body
        assert "canary" not in document.body.lower()
