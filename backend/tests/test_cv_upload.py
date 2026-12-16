from __future__ import annotations

import io
import re

from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from prospectai.paths import AppPaths
from tests.conftest import make_pdf


def upload(client: TestClient, name: str, data: bytes, content_type: str = "application/pdf"):
    return client.post("/api/profile/cv", files={"file": (name, data, content_type)})


def test_pdf_upload_is_stored_under_random_name(
    client: TestClient, app_paths: AppPaths, fictional_pdf: bytes
) -> None:
    response = upload(client, "../../evil/Alex CV.pdf", fictional_pdf)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["cv"]["original_name"] == "Alex CV.pdf"
    assert body["cv"]["size_bytes"] == len(fictional_pdf)

    stored = list(app_paths.cv_dir.iterdir())
    assert len(stored) == 1
    assert re.fullmatch(r"[0-9a-f]{32}\.pdf", stored[0].name)
    assert stored[0].read_bytes() == fictional_pdf


def test_new_upload_replaces_the_previous_file(
    client: TestClient, app_paths: AppPaths, fictional_pdf: bytes
) -> None:
    upload(client, "a.pdf", fictional_pdf)
    upload(client, "b.pdf", make_pdf("Second fictional CV with Rust"))
    assert len(list(app_paths.cv_dir.iterdir())) == 1


def test_plain_text_cv_is_accepted(client: TestClient) -> None:
    response = upload(client, "cv.txt", b"Python and React developer", "text/plain")
    assert response.status_code == 201
    assert {s["text"] for s in response.json()["suggestions"]} >= {"Python", "React"}


def test_rejects_wrong_extension(client: TestClient) -> None:
    assert upload(client, "cv.exe", b"MZ...").status_code == 422
    assert upload(client, "cv.docx", b"PK...").status_code == 422


def test_rejects_pdf_extension_without_pdf_magic(client: TestClient) -> None:
    response = upload(client, "cv.pdf", b"<html>not a pdf</html>")
    assert response.status_code == 422
    assert "not a valid PDF" in response.json()["detail"]


def test_rejects_binary_text_file(client: TestClient) -> None:
    assert upload(client, "cv.txt", b"abc\x00def", "text/plain").status_code == 422


def test_rejects_too_many_pages(client: TestClient) -> None:
    response = upload(client, "long.pdf", make_pdf("page", pages=4))
    assert response.status_code == 422
    assert "pages" in response.json()["detail"]


def test_rejects_password_protected_pdf(client: TestClient, fictional_pdf: bytes) -> None:
    reader = PdfReader(io.BytesIO(fictional_pdf))
    writer = PdfWriter(clone_from=reader)
    writer.encrypt(user_password="fictional-pw", algorithm="RC4-128")  # privacy-audit: allow
    locked = io.BytesIO()
    writer.write(locked)
    response = upload(client, "locked.pdf", locked.getvalue())
    assert response.status_code == 422
    assert "Password-protected" in response.json()["detail"]


def test_rejects_broken_pdf_without_storing_it(client: TestClient, app_paths: AppPaths) -> None:
    response = upload(client, "broken.pdf", b"%PDF-1.7\n1 0 obj << /Type /Catalog >>\ntrailer")
    assert response.status_code == 422
    assert "could not be read" in response.json()["detail"]
    assert not any(app_paths.cv_dir.iterdir())


def test_compressed_pdf_is_read_but_a_pdf_bomb_is_rejected(client: TestClient) -> None:
    small = make_pdf("Python and React developer", padding=10_000)
    assert upload(client, "cv.pdf", small).status_code == 201
    bomb = make_pdf("Python", padding=12 * 1024 * 1024)  # 12 KB that expands to 12 MB
    assert len(bomb) < 100_000
    response = upload(client, "bomb.pdf", bomb)
    assert response.status_code == 422
    assert "could not be read" in response.json()["detail"]


def test_rejects_files_over_the_size_limit(client: TestClient) -> None:
    big = b"%PDF-1.7\n" + b"0" * (1024 * 1024 + 10)
    assert upload(client, "big.pdf", big).status_code == 413


def test_rejects_empty_file(client: TestClient) -> None:
    assert upload(client, "empty.pdf", b"").status_code == 422


def test_delete_cv_removes_the_file(
    client: TestClient, app_paths: AppPaths, fictional_pdf: bytes
) -> None:
    upload(client, "cv.pdf", fictional_pdf)
    assert client.delete("/api/profile/cv").status_code == 204
    assert list(app_paths.cv_dir.iterdir()) == []
    assert client.get("/api/profile").json()["cv"] is None
