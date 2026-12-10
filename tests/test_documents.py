"""Upload, download, and chunking. These tests never download the embedding model."""

import zipfile
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.documents.chunking import chunk_text, clean_text
from app.documents.files import UploadRejected, accept_upload, stored_path, upload_root
from app.embeddings import embed_texts, fake_embed
from tests.factory import PASSWORD, add_person, add_tenant, open_as

SECRET = "HR-SECRET-BANDS"
FILENAME = "hr-comp-bands.txt"


def _login(client: TestClient, email: str) -> str:
    response = client.post("/api/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def _upload(
    client: TestClient,
    csrf: str,
    *,
    filename: str,
    content: bytes,
    content_type: str = "text/plain",
    form: dict[str, str] | None = None,
):
    return client.post(
        "/api/documents",
        files={"file": (filename, content, content_type)},
        data=form or {},
        headers={"X-CSRF-Token": csrf},
    )


def _as(client: TestClient, email: str) -> str:
    client.cookies.clear()
    return _login(client, email)


def _pdf_bytes(sentence: str) -> bytes:
    return _minimal_pdf(sentence)


def _minimal_pdf(sentence: str) -> bytes:
    safe = "".join(character for character in sentence if character.isalnum() or character == " ")
    stream = f"BT /F1 18 Tf 36 120 Td ({safe}) Tj ET".encode()
    objects = [
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n",
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n",
        (
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>endobj\n"
        ),
        b"4 0 obj<< /Length " + str(len(stream)).encode() + b" >>stream\n" + stream + b"\nendstream\nendobj\n",
        b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)
    xref_at = len(body)
    body.extend(f"xref\n0 {len(offsets)}\n".encode())
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        body.extend(f"{offset:010d} 00000 n \n".encode())
    body.extend(f"trailer<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode())
    return bytes(body)


def _docx_bytes(sentence: str) -> bytes:
    document = Document()
    document.add_paragraph(sentence)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_clean_text_strips_controls_and_chunks_overlap() -> None:
    assert clean_text("a\x00b\r\nc\n\n\nd") == "ab\nc\n\nd"
    words = [f"w{index}" for index in range(25)]
    chunks = chunk_text(" ".join(words), size=10, overlap=4)
    assert [chunk.split() for chunk in chunks] == [
        words[0:10],
        words[6:16],
        words[12:22],
        words[18:25],
    ]
    assert chunk_text("only a few words", size=200, overlap=40) == ["only a few words"]
    assert chunk_text("   ", size=200, overlap=40) == []


def test_tests_use_the_fake_embedder() -> None:
    assert get_settings().app_env == "test"
    assert embed_texts(["pay band"]) == [fake_embed("pay band")]
    assert len(embed_texts(["pay band"])[0]) == 384


def test_invalid_uploads_and_path_traversal_are_rejected(client: TestClient, monkeypatch) -> None:
    tenant_id = add_tenant("Acme")
    add_person(tenant_id=tenant_id, email="rahul@acme.test", role="engineering")
    csrf = _login(client, "rahul@acme.test")
    before = set(upload_root().iterdir())

    rejected_names = [
        "../secret.txt",
        "..\\secret.txt",
        "/etc/passwd.txt",
        "nested/secret.txt",
        "....//etc/passwd.txt",
        "malware.exe",
    ]
    with pytest.raises(UploadRejected):
        accept_upload("notes\x00.txt", b"hello")
    for name in rejected_names:
        response = _upload(client, csrf, filename=name, content=b"not stored")
        assert response.status_code == 400, name
        assert "passwd" not in response.text
        assert "secret.txt" not in response.text
        assert name not in response.text

    not_pdf = _upload(client, csrf, filename="bands.pdf", content=b"this is plain text", content_type="application/pdf")
    assert not_pdf.status_code == 400
    assert "this is plain text" not in not_pdf.text

    not_text = _upload(client, csrf, filename="notes.txt", content=b"%PDF-1.7\nsecret")
    assert not_text.status_code == 400
    assert "secret" not in not_text.text

    nul = _upload(client, csrf, filename="notes.txt", content=b"hello\x00world")
    assert nul.status_code == 400

    empty = _upload(client, csrf, filename="notes.txt", content=b"")
    assert empty.status_code == 400

    fake_zip = BytesIO()
    with zipfile.ZipFile(fake_zip, "w") as archive:
        archive.writestr("hello.txt", "not a word document")
    disguised = _upload(
        client,
        csrf,
        filename="notes.docx",
        content=fake_zip.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert disguised.status_code == 400

    monkeypatch.setattr(get_settings(), "max_upload_bytes", 16)
    too_big = _upload(client, csrf, filename="notes.txt", content=b"x" * 17)
    assert too_big.status_code == 413

    assert set(upload_root().iterdir()) == before


def test_upload_stores_chunks_for_the_callers_tenant_and_role(client: TestClient) -> None:
    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    rahul = add_person(tenant_id=acme, email="rahul@acme.test", role="engineering")
    add_person(tenant_id=acme, email="fiona@acme.test", role="finance")
    csrf = _login(client, rahul.email)
    words = " ".join(f"t{index}" for index in range(250))
    created = _upload(
        client,
        csrf,
        filename="onboarding.txt",
        content=words.encode(),
        form={"allowed_roles": "all,hr", "tenant_id": str(globex)},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["allowed_roles"] == ["engineering"]
    assert body["status"] == "ready"
    assert "t0" not in created.text
    document_id = UUID(body["id"])
    path = stored_path(document_id)
    try:
        assert path.is_file()
        assert path.name == str(document_id)
        assert path.parent == upload_root()
        assert path.stat().st_mode & 0o777 == 0o600
        with open_as(rahul) as session:
            rows = (
                session.execute(
                    text(
                        """
                    SELECT tenant_id, allowed_roles, chunk_index, content, vector_dims(embedding) AS dims
                    FROM chunks
                    WHERE document_id = :id
                    ORDER BY chunk_index
                    """
                    ),
                    {"id": document_id},
                )
                .mappings()
                .all()
            )
            detail = " ".join(session.execute(text("SELECT detail::text FROM audit_events")).scalars().all())
        assert [row["chunk_index"] for row in rows] == [0, 1]
        assert rows[0]["tenant_id"] == acme
        assert list(rows[0]["allowed_roles"]) == ["engineering"]
        assert rows[0]["content"].split()[0] == "t0"
        assert rows[1]["content"].split()[0] == "t160"
        assert rows[0]["dims"] == 384
        assert "t0" not in detail
    finally:
        path.unlink(missing_ok=True)

    _as(client, "fiona@acme.test")
    hidden = client.get(f"/api/documents/{document_id}")
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Document not found"
    assert "onboarding.txt" not in hidden.text
    listed = client.get("/api/documents")
    assert listed.status_code == 200
    assert listed.json() == []


def test_download_hides_forbidden_documents(client: TestClient) -> None:
    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    aisha = add_person(tenant_id=acme, email="aisha@acme.test", role="hr", display_name="Aisha")
    add_person(tenant_id=acme, email="fiona@acme.test", role="finance", display_name="Fiona")
    add_person(tenant_id=acme, email="alex@acme.test", role="engineering", is_admin=True, display_name="Alex")
    add_person(tenant_id=globex, email="helena@globex.test", role="hr", display_name="Helena")
    csrf = _login(client, aisha.email)
    created = _upload(client, csrf, filename=FILENAME, content=f"Bands {SECRET}".encode())
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]
    path = stored_path(UUID(document_id))
    try:
        own = client.get(f"/api/documents/{document_id}/download")
        assert own.status_code == 200
        assert SECRET.encode() in own.content

        _as(client, "fiona@acme.test")
        forbidden = client.get(f"/api/documents/{document_id}/download")
        missing = client.get(f"/api/documents/{uuid4()}/download")
        assert forbidden.status_code == missing.status_code == 404
        assert forbidden.json() == missing.json() == {"detail": "Document not found"}
        assert FILENAME not in forbidden.text
        assert SECRET not in forbidden.text
        assert FILENAME not in missing.text

        _as(client, "alex@acme.test")
        admin_download = client.get(f"/api/documents/{document_id}/download")
        assert admin_download.status_code == 404
        assert admin_download.json()["detail"] == "Document not found"
        assert FILENAME not in admin_download.text
        assert SECRET not in admin_download.text
        names = [row["original_filename"] for row in client.get("/api/documents").json()]
        assert FILENAME in names

        _as(client, "helena@globex.test")
        other_company = client.get(f"/api/documents/{document_id}/download")
        assert other_company.status_code == 404
        assert other_company.json() == {"detail": "Document not found"}
        assert FILENAME not in other_company.text
        assert SECRET not in other_company.text
    finally:
        path.unlink(missing_ok=True)


def test_permission_update_reprocess_and_delete(client: TestClient) -> None:
    acme = add_tenant("Acme")
    aisha = add_person(tenant_id=acme, email="aisha@acme.test", role="hr", display_name="Aisha")
    fiona = add_person(tenant_id=acme, email="fiona@acme.test", role="finance", display_name="Fiona")
    alex = add_person(tenant_id=acme, email="alex@acme.test", role="engineering", is_admin=True, display_name="Alex")
    csrf = _login(client, aisha.email)
    created = _upload(client, csrf, filename=FILENAME, content=f"Bands {SECRET} version-one".encode())
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]
    path = stored_path(UUID(document_id))
    try:
        denied = client.put(
            f"/api/documents/{document_id}/permissions",
            json={"allowed_roles": ["finance"], "tenant_id": str(uuid4())},
            headers={"X-CSRF-Token": csrf},
        )
        assert denied.status_code == 403

        alex_csrf = _as(client, alex.email)
        changed = client.put(
            f"/api/documents/{document_id}/permissions",
            json={"allowed_roles": ["finance"], "tenant_id": str(uuid4())},
            headers={"X-CSRF-Token": alex_csrf},
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["allowed_roles"] == ["finance"]
        assert SECRET not in changed.text

        with open_as(aisha) as session:
            assert session.execute(text("SELECT content FROM chunks")).scalars().all() == []
        with open_as(alex) as session:
            assert session.execute(text("SELECT content FROM chunks")).scalars().all() == []
        with open_as(fiona) as session:
            visible = session.execute(text("SELECT content, allowed_roles FROM chunks")).mappings().one()
        assert SECRET in visible["content"]
        assert list(visible["allowed_roles"]) == ["finance"]

        path.write_bytes(b"Bands HR-SECRET-BANDS version-two")
        fiona_csrf = _as(client, fiona.email)
        blocked = client.post(f"/api/documents/{document_id}/reprocess", headers={"X-CSRF-Token": "nope"})
        assert blocked.status_code == 403
        refreshed = client.post(
            f"/api/documents/{document_id}/reprocess",
            headers={"X-CSRF-Token": fiona_csrf},
        )
        assert refreshed.status_code == 200, refreshed.text
        assert "version-two" not in refreshed.text
        with open_as(fiona) as session:
            assert "version-two" in session.execute(text("SELECT content FROM chunks")).scalar_one()

        blocked_delete = client.delete(
            f"/api/documents/{document_id}",
            headers={"X-CSRF-Token": fiona_csrf},
        )
        assert blocked_delete.status_code == 404
        assert FILENAME not in blocked_delete.text
        assert SECRET not in blocked_delete.text

        alex_csrf = _as(client, alex.email)
        removed = client.delete(
            f"/api/documents/{document_id}",
            headers={"X-CSRF-Token": alex_csrf},
        )
        assert removed.status_code == 200
        assert client.get(f"/api/documents/{document_id}").status_code == 404
        assert not path.exists()
        with open_as(fiona) as session:
            assert session.execute(text("SELECT count(*) FROM chunks")).scalar_one() == 0
    finally:
        path.unlink(missing_ok=True)


def test_pdf_and_docx_uploads_extract_text(client: TestClient) -> None:
    tenant_id = add_tenant("Acme")
    aisha = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr", display_name="Aisha")
    csrf = _login(client, aisha.email)
    pdf = _upload(
        client,
        csrf,
        filename="bands.pdf",
        content=_pdf_bytes("PDFBANDS"),
        content_type="application/pdf",
    )
    docx = _upload(
        client,
        csrf,
        filename="bands.docx",
        content=_docx_bytes("DOCXBANDS"),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    paths = []
    try:
        assert pdf.status_code == 201, pdf.text
        assert docx.status_code == 201, docx.text
        paths = [stored_path(UUID(pdf.json()["id"])), stored_path(UUID(docx.json()["id"]))]
        with open_as(aisha) as session:
            contents = " ".join(session.execute(text("SELECT content FROM chunks")).scalars().all())
        assert "PDFBANDS" in contents
        assert "DOCXBANDS" in contents
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
