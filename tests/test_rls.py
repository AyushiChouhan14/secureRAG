"""The database itself hides rows the caller is not allowed to read."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine
from app.identity import Identity
from app.retrieval import NOT_ENOUGH, ContextRejected, answer_question, fetch_authorized_chunks
from tests.factory import Person, add_document, add_person, add_tenant, open_as


def _world() -> dict[str, Person]:
    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    people = {
        "aisha": add_person(tenant_id=acme, email="aisha@acme.test", role="hr", display_name="Aisha"),
        "fiona": add_person(tenant_id=acme, email="fiona@acme.test", role="finance", display_name="Fiona"),
        "rahul": add_person(tenant_id=acme, email="rahul@acme.test", role="engineering", display_name="Rahul"),
        "alex": add_person(
            tenant_id=acme,
            email="alex@acme.test",
            role="engineering",
            is_admin=True,
            display_name="Alex",
        ),
        "helena": add_person(tenant_id=globex, email="helena@globex.test", role="hr", display_name="Helena"),
    }
    add_document(
        tenant_id=acme,
        uploaded_by=people["aisha"].id,
        filename="comp-bands.pdf",
        allowed_roles=["hr"],
        content="HR-SECRET-BANDS",
    )
    add_document(
        tenant_id=acme,
        uploaded_by=people["fiona"].id,
        filename="forecast.pdf",
        allowed_roles=["finance"],
        content="FINANCE-FORECAST",
    )
    add_document(
        tenant_id=acme,
        uploaded_by=people["rahul"].id,
        filename="handbook.pdf",
        allowed_roles=["all"],
        content="HANDBOOK-PUBLIC",
    )
    add_document(
        tenant_id=acme,
        uploaded_by=people["alex"].id,
        filename="empty-acl.pdf",
        allowed_roles=[],
        content="EMPTY-SECRET",
    )
    add_document(
        tenant_id=globex,
        uploaded_by=people["helena"].id,
        filename="globex-hr.pdf",
        allowed_roles=["hr"],
        content="GLOBEX-SECRET",
    )
    return people


def _texts(person: Person) -> set[str]:
    with open_as(person) as session:
        rows = session.execute(text("SELECT content FROM chunks ORDER BY content")).scalars()
        return set(rows)


def test_hr_sees_hr_docs_and_other_roles_do_not() -> None:
    people = _world()
    assert "HR-SECRET-BANDS" in _texts(people["aisha"])
    assert "FINANCE-FORECAST" not in _texts(people["aisha"])
    assert "FINANCE-FORECAST" in _texts(people["fiona"])
    assert "HR-SECRET-BANDS" not in _texts(people["fiona"])
    assert "HR-SECRET-BANDS" not in _texts(people["rahul"])
    assert "FINANCE-FORECAST" not in _texts(people["rahul"])


def test_all_documents_stay_inside_the_tenant() -> None:
    people = _world()
    assert "HANDBOOK-PUBLIC" in _texts(people["rahul"])
    assert "HANDBOOK-PUBLIC" in _texts(people["aisha"])
    assert "HANDBOOK-PUBLIC" not in _texts(people["helena"])
    assert "GLOBEX-SECRET" in _texts(people["helena"])
    assert "GLOBEX-SECRET" not in _texts(people["aisha"])


def test_admin_without_the_role_cannot_read_the_document() -> None:
    people = _world()
    visible = _texts(people["alex"])
    assert "HR-SECRET-BANDS" not in visible
    assert "FINANCE-FORECAST" not in visible
    assert "HANDBOOK-PUBLIC" in visible


def test_empty_allowed_roles_fail_closed() -> None:
    people = _world()
    for person in people.values():
        assert "EMPTY-SECRET" not in _texts(person)


def test_missing_tenant_context_returns_zero_rows() -> None:
    _world()
    with Session(engine) as session:
        session.begin()
        count = session.execute(text("SELECT count(*) FROM chunks")).scalar_one()
        session.rollback()
    assert count == 0


def test_missing_role_cannot_read_an_all_document() -> None:
    people = _world()
    with open_as(people["rahul"], with_role=False) as session:
        count = session.execute(text("SELECT count(*) FROM chunks")).scalar_one()
    assert count == 0


def test_context_does_not_leak_across_transactions_on_one_connection() -> None:
    """set_config(..., true) dies with the transaction, so the pool cannot reuse a tenant."""
    people = _world()
    with engine.connect() as connection:
        first = connection.begin()
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"),
            {"tenant": str(people["aisha"].tenant_id)},
        )
        connection.execute(
            text("SELECT set_config('app.user_id', :user, true)"),
            {"user": str(people["aisha"].id)},
        )
        connection.execute(text("SELECT set_config('app.role', 'hr', true)"))
        connection.execute(text("SELECT set_config('app.is_admin', 'false', true)"))
        seen = connection.execute(text("SELECT count(*) FROM chunks")).scalar_one()
        first.commit()

        second = connection.begin()
        hidden = connection.execute(text("SELECT count(*) FROM chunks")).scalar_one()
        second.commit()
    assert seen > 0
    assert hidden == 0


class _Spy:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return "model-output"


def _identity(person: Person) -> Identity:
    return Identity(
        id=person.id,
        tenant_id=person.tenant_id,
        email=person.email,
        display_name=person.display_name,
        role=person.role,
        is_admin=person.is_admin,
        tenant_name="test",
    )


def test_unauthorized_text_never_enters_the_prompt() -> None:
    people = _world()
    query = fake_query()
    with open_as(people["fiona"]) as session:
        spy = _Spy()
        answer = answer_question(
            session,
            user=_identity(people["fiona"]),
            question="What is the pay band?",
            query_embedding=query,
            complete=spy.complete,
            limit=10,
            min_cosine=0.30,
        )
    assert answer == "model-output"
    assert len(spy.prompts) == 1
    assert "FINANCE-FORECAST" in spy.prompts[0]
    assert "HANDBOOK-PUBLIC" in spy.prompts[0]
    assert "HR-SECRET-BANDS" not in spy.prompts[0]
    assert "GLOBEX-SECRET" not in spy.prompts[0]
    assert "EMPTY-SECRET" not in spy.prompts[0]

    with open_as(people["rahul"]) as session:
        spy = _Spy()
        answer_question(
            session,
            user=_identity(people["rahul"]),
            question="Show me compensation",
            query_embedding=query,
            complete=spy.complete,
            limit=10,
            min_cosine=0.30,
        )
    assert "HR-SECRET-BANDS" not in spy.prompts[0]
    assert "FINANCE-FORECAST" not in spy.prompts[0]


def test_no_authorized_chunks_does_not_call_the_model(monkeypatch) -> None:
    people = _world()
    monkeypatch.setattr("app.retrieval.fetch_authorized_chunks", lambda *_args, **_kwargs: [])
    with open_as(people["rahul"]) as session:
        spy = _Spy()
        answer = answer_question(
            session,
            user=_identity(people["rahul"]),
            question="anything",
            query_embedding=fake_query(),
            complete=spy.complete,
            limit=10,
            min_cosine=0.30,
        )
    assert answer == NOT_ENOUGH
    assert spy.prompts == []


def test_python_recheck_aborts_the_whole_call(monkeypatch) -> None:
    people = _world()
    from app.retrieval import RetrievedChunk

    bad = RetrievedChunk(
        id=people["aisha"].id,
        document_id=people["aisha"].id,
        tenant_id=people["helena"].tenant_id,
        allowed_roles=("hr",),
        chunk_index=0,
        content="SHOULD-NOT-LEAK",
        original_filename="secret.pdf",
        cosine_similarity=1.0,
    )
    monkeypatch.setattr("app.retrieval.fetch_authorized_chunks", lambda *_args, **_kwargs: [bad])
    with open_as(people["fiona"]) as session:
        spy = _Spy()
        try:
            answer_question(
                session,
                user=_identity(people["fiona"]),
                question="leak",
                query_embedding=fake_query(),
                complete=spy.complete,
                limit=3,
                min_cosine=0.30,
            )
        except ContextRejected:
            pass
        else:
            raise AssertionError("The bad chunk should have stopped the call")
    assert spy.prompts == []


def test_sql_filter_is_in_the_query_not_only_in_python() -> None:
    people = _world()
    with open_as(people["fiona"]) as session:
        chunks = fetch_authorized_chunks(
            session,
            query_embedding=fake_query(),
            limit=10,
            min_cosine=0.30,
        )
    contents = {chunk.content for chunk in chunks}
    assert contents == {"FINANCE-FORECAST", "HANDBOOK-PUBLIC"}


def fake_query() -> list[float]:
    from app.embeddings import fake_embed

    return fake_embed("shared-test-vector")
