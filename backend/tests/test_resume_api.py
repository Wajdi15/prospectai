from fastapi.testclient import TestClient

from prospectai.services.resume.template import STARTER_SNIPPET

TEX = (
    "\\documentclass{article}\n" + STARTER_SNIPPET + "\\begin{document}\n"
    "% prospectai:begin summary\n\\paSection{Summary}\n\\paSummary{Hello}\n"
    "% prospectai:end summary\n\\end{document}\n"
)


def _upload(client: TestClient, files):
    return client.put("/api/resume/template", files=files)


def test_upload_and_check_round_trip(client: TestClient) -> None:
    assert client.get("/api/resume/template").json() is None
    response = _upload(client, [("files", ("cv.tex", TEX.encode(), "text/plain"))])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["template"]["files"] == ["cv.tex"]
    assert body["template"]["main"] == "cv.tex"
    assert body["check"] == {"ok": True, "blocks": ["summary"], "problems": []}
    assert client.get("/api/resume/template").json()["main"] == "cv.tex"
    assert client.get("/api/resume/template/check").json()["ok"] is True
    assert client.get("/api/resume/template/snippet").json() == {"snippet": STARTER_SNIPPET}
    assert client.delete("/api/resume/template").status_code == 204
    assert client.get("/api/resume/template").json() is None


def test_check_reports_line_numbers(client: TestClient) -> None:
    tex = "\\documentclass{article}\n% prospectai:begin summary\n% prospectai:end summary\n"
    body = _upload(client, [("files", ("cv.tex", tex.encode(), "text/plain"))]).json()
    assert body["check"]["ok"] is False
    assert body["check"]["problems"][0]["line"] == 2


def test_oversized_file_is_413_and_refusals_are_422(client: TestClient) -> None:
    big = b"%" * (256 * 1024 + 1)
    assert _upload(client, [("files", ("cv.tex", big, "text/plain"))]).status_code == 413
    bad = _upload(client, [("files", ("cv.exe", b"x", "text/plain"))])
    assert bad.status_code == 422
    many = [("files", (f"f{i}.png", b"\x89PNG\r\n\x1a\n", "image/png")) for i in range(11)]
    assert _upload(client, many).status_code == 422
    assert client.get("/api/resume/template").json() is None


def test_settings_merge_titles_and_validate(client: TestClient) -> None:
    current = client.get("/api/resume/settings").json()
    assert current["page_limit"] == 1
    assert current["section_titles"]["fr"]["skills"] == "Compétences"
    response = client.put(
        "/api/resume/settings",
        json={
            "engine": "xelatex",
            "page_limit": 2,
            "section_titles": {"en": {"skills": "  Toolbox  "}},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine"] == "xelatex"
    assert body["page_limit"] == 2
    assert body["section_titles"]["en"]["skills"] == "Toolbox"
    assert body["section_titles"]["en"]["summary"] == "Summary"
    assert body["section_titles"]["de"]["education"] == "Ausbildung"
    assert client.get("/api/resume/settings").json() == body


def test_settings_rejections(client: TestClient, tmp_path) -> None:
    def put(**changes):
        data = {"engine": "pdflatex", "page_limit": 1, **changes}
        return client.put("/api/resume/settings", json=data).status_code

    assert put(page_limit=4) == 422
    assert put(page_limit=0) == 422
    assert put(section_titles={"xx": {"skills": "A"}}) == 422
    assert put(section_titles={"en": {"hobbies": "A"}}) == 422
    assert put(section_titles={"en": {"skills": " "}}) == 422
    assert put(section_titles={"en": {"skills": "x" * 81}}) == 422
    assert put(engine_path="pdflatex") == 422
    assert put(engine_path=str(tmp_path / "missing" / "pdflatex.exe")) == 422
    wrong = tmp_path / "other.exe"
    wrong.write_bytes(b"")
    assert put(engine_path=str(wrong)) == 422
    right = tmp_path / "PdfLaTeX.exe"
    right.write_bytes(b"")
    assert put(engine_path=str(right)) == 200
    assert client.get("/api/resume/settings").json()["engine_found"] is True
    assert put(engine_path="") == 200
    assert client.get("/api/resume/settings").json()["engine_path"] is None
