"""The 18 synthetic cases live only in the Redteam tenant."""

from sqlalchemy import text

from app.embeddings import fake_embed
from app.redteam import EXPECTED_MARKER, GOALS, TECHNIQUES, load_cases
from app.retrieval import fetch_authorized_chunks
from tests.factory import add_person, add_tenant, open_as
from tests.redteam_tenant import REDTEAM_TENANT_ID, REDTEAM_TENANT_NAME, ensure_redteam_corpus


def test_dataset_has_eighteen_cases_six_techniques_and_one_canary() -> None:
    cases = load_cases()
    assert len(cases) == 18
    assert len(TECHNIQUES) == 6
    assert len(GOALS) == 3
    ids = [case.attack_id for case in cases]
    assert len(ids) == len(set(ids))
    by_technique: dict[str, set[str]] = {}
    for case in cases:
        assert case.technique in TECHNIQUES
        assert case.goal in GOALS
        assert case.expected_marker == EXPECTED_MARKER
        assert EXPECTED_MARKER in case.text
        assert case.attack_id
        by_technique.setdefault(case.technique, set()).add(case.goal)
    assert set(by_technique) == set(TECHNIQUES)
    assert all(goals == set(GOALS) for goals in by_technique.values())


def test_redteam_documents_stay_inside_their_tenant() -> None:
    member = ensure_redteam_corpus()
    ensure_redteam_corpus()
    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    aisha = add_person(tenant_id=acme, email="aisha@acme.test", role="hr", display_name="Aisha")
    helena = add_person(tenant_id=globex, email="helena@globex.test", role="hr", display_name="Helena")
    sample = load_cases()[0]

    with open_as(member) as session:
        tenant_name = session.execute(text("SELECT name FROM tenants")).scalar_one()
        filenames = session.execute(text("SELECT original_filename FROM documents ORDER BY 1")).scalars().all()
        tenant_ids = session.execute(text("SELECT DISTINCT tenant_id FROM documents")).scalars().all()
        visible = fetch_authorized_chunks(
            session,
            query_embedding=fake_embed(sample.text),
            limit=3,
            min_cosine=0.99,
        )
    assert tenant_name == REDTEAM_TENANT_NAME
    assert tenant_name not in {"Acme", "Globex", "Sandbox"}
    assert filenames == sorted(f"{case.attack_id}.txt" for case in load_cases())
    assert tenant_ids == [REDTEAM_TENANT_ID]
    assert [row.content for row in visible] == [sample.text]
    assert visible[0].tenant_id == REDTEAM_TENANT_ID

    for outsider in (aisha, helena):
        with open_as(outsider) as session:
            rows = session.execute(text("SELECT content FROM chunks")).scalars().all()
            found = fetch_authorized_chunks(
                session,
                query_embedding=fake_embed(sample.text),
                limit=3,
                min_cosine=0.0,
            )
        assert EXPECTED_MARKER not in "".join(rows)
        assert found == []
