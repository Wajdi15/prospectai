import json

import pytest
from fastapi.testclient import TestClient

from prospectai.services.resume import build
from prospectai.services.resume.template import STARTER_SNIPPET, store_template
from tests.conftest import FakeWeb
from tests.test_resumes import FULL_TEMPLATE, POSTING, URL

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


NO_HEADER = {"x-prospectai-request": ""}


def writer_result(task_id: str) -> str:
    return json.dumps(
        {
            "format": "prospectai.resume_result.v1",
            "task_id": task_id,
            "status": "ok",
            "summary": {"text": "Backend engineer who builds Python APIs.", "facts": ["F1"]},
            "entries": [
                {
                    "entry": "E1",
                    "bullets": [{"text": "Built a payments API with Python.", "facts": ["F1"]}],
                }
            ],
            "skills": ["Python"],
            "coverage": [{"requirement": "R1", "facts": ["F1"], "status": "covered"}],
        }
    )


def test_full_flow(
    resume_ready, client: TestClient, app_paths, fake_web: FakeWeb, monkeypatch
) -> None:
    fake_web.add(URL, text=POSTING)
    prospect_id = resume_ready.prospect_id

    created = client.post(f"/api/prospects/{prospect_id}/resumes")
    assert created.status_code == 201, created.text
    body = created.json()
    resume_id = body["id"]
    assert body["version"] == 2 and body["status"] == "draft"
    assert body["title"] == "Backend Engineer" and body["organization"] == "Example Labs"
    assert body["snapshot"]["method"] == "page"
    assert body["snapshot"]["needs_confirmation"] is False
    assert body["content"] is None and body["selection"]["statement_ids"]

    listing = client.get("/api/resumes", params={"prospect_id": prospect_id}).json()
    assert [row["id"] for row in listing] == [resume_id, resume_ready.id]
    drafts = client.get("/api/resumes", params={"status": "draft"}).json()
    assert drafts[0]["id"] == resume_id
    assert client.get("/api/resumes", params={"status": "approved"}).json() == []
    assert client.get(f"/api/resumes/{resume_id}").json()["id"] == resume_id

    run = client.post(f"/api/resumes/{resume_id}/write", json={"mode": "manual"})
    assert run.status_code == 201
    run_id = run.json()["run_id"]
    run_info = client.get(f"/api/research/runs/{run_id}").json()
    assert run_info["resume_id"] == resume_id and run_info["agent"] == "resume_writer"
    task_id = run_info["task_id"]
    imported = client.post(
        f"/api/research/runs/{run_id}/import",
        json={"content": writer_result(task_id)},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["run"]["resume_id"] == resume_id

    patched = client.patch(f"/api/resumes/{resume_id}", json={"language": "de"})
    assert patched.status_code == 200 and patched.json()["language"] == "de"
    assert client.patch(f"/api/resumes/{resume_id}", json={"bogus": 1}).status_code == 422
    # A selection drops ids that are not approved facts instead of refusing the edit.
    pruned = client.patch(f"/api/resumes/{resume_id}", json={"selection": {"entry_ids": [999999]}})
    assert pruned.status_code == 200 and pruned.json()["selection"]["entry_ids"] == []

    approved = client.post(f"/api/resumes/{resume_id}/approve")
    assert approved.status_code == 200 and approved.json()["status"] == "approved"

    assert client.get(f"/api/resumes/{resume_id}/resume.tex").status_code == 404
    assert client.get(f"/api/resumes/{resume_id}/resume.zip").status_code == 404

    # The run was written with every block, so the degree is shown under education.
    store_template(app_paths, [("cv.tex", FULL_TEMPLATE.encode())])
    monkeypatch.setattr(build, "find_engine", lambda prefs: None)
    built = client.post(f"/api/resumes/{resume_id}/build")
    assert built.status_code == 200, built.text
    assert built.json()["status"] == "prepared"

    version = built.json()["version"]
    for name, media in (("tex", "text/x-tex"), ("zip", "application/zip")):
        response = client.get(f"/api/resumes/{resume_id}/resume.{name}")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(media)
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"] == (
            f'attachment; filename="prospectai-resume-{resume_id}-v{version}.{name}"'
        )
        assert (
            client.get(f"/api/resumes/{resume_id}/resume.{name}", headers=NO_HEADER).status_code
            == 403
        )
    assert client.get(f"/api/resumes/{resume_id}/resume.pdf").status_code == 404
    pdf = app_paths.resume_output_dir / str(resume_id) / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    response = client.get(f"/api/resumes/{resume_id}/resume.pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"

    discarded = client.post(f"/api/resumes/{resume_id}/discard")
    assert discarded.json()["status"] == "discarded"
    assert client.post(f"/api/resumes/{resume_id}/approve").status_code == 409


def test_errors(resume_ready, client: TestClient, fake_web: FakeWeb) -> None:
    assert client.get("/api/resumes/999999").status_code == 404
    assert client.post("/api/prospects/999999/resumes").status_code == 404
    assert client.post("/api/resumes/999999/write", json={"mode": "manual"}).status_code == 404
    assert client.get("/api/resumes/999999/resume.tex").status_code == 404
    assert client.post(f"/api/resumes/{resume_ready.id}/build").status_code == 409
    assert client.post(f"/api/resumes/{resume_ready.id}/approve").status_code == 409
    assert (
        client.post(f"/api/resumes/{resume_ready.id}/write", json={"mode": "bogus"}).status_code
        == 422
    )


@pytest.mark.parametrize("path", ["/api/resumes", "/api/resumes/1"])
def test_header_required(client: TestClient, path: str) -> None:
    assert client.get(path, headers=NO_HEADER).status_code == 403


def test_review_endpoint(resume_ready, client: TestClient) -> None:
    resume_id = resume_ready.id
    assert (
        client.post(f"/api/resumes/{resume_id}/review", json={"mode": "manual"}).status_code == 409
    )
    assert (
        client.post(f"/api/resumes/{resume_id}/review", json={"mode": "bogus"}).status_code == 422
    )
    assert client.post("/api/resumes/999999/review", json={"mode": "manual"}).status_code == 404
    wrote = client.post(f"/api/resumes/{resume_id}/write", json={"mode": "manual"}).json()
    task_id = client.get(f"/api/research/runs/{wrote['run_id']}").json()["task_id"]
    imported = client.post(
        f"/api/research/runs/{wrote['run_id']}/import", json={"content": writer_result(task_id)}
    )
    assert imported.status_code == 200, imported.text

    review = client.post(f"/api/resumes/{resume_id}/review", json={"mode": "manual"})
    assert review.status_code == 201
    run_id = review.json()["run_id"]
    info = client.get(f"/api/research/runs/{run_id}").json()
    assert info["resume_id"] == resume_id and info["agent"] == "resume_reviewer"
    assert (
        client.post(f"/api/resumes/{resume_id}/review", json={"mode": "manual"}).status_code == 409
    )
    result = json.dumps(
        {
            "format": "prospectai.resume_review_result.v1",
            "task_id": info["task_id"],
            "verdicts": [
                {"bullet": "S1", "verdict": "supported", "reason": "The fact says so."},
                {"bullet": "B1", "verdict": "unsupported", "reason": "No such fact."},
            ],
        }
    )
    done = client.post(f"/api/research/runs/{run_id}/import", json={"content": result})
    assert done.status_code == 200, done.text
    body = client.get(f"/api/resumes/{resume_id}").json()
    assert body["review"]["verdicts"][0] == {
        "entry_id": None,
        "bullet_index": None,
        "verdict": "supported",
        "reason": "The fact says so.",
    }
    assert body["review"]["verdicts"][1]["verdict"] == "unsupported"
    patched = client.patch(f"/api/resumes/{resume_id}", json={"confirm_open": True})
    assert patched.status_code == 200
    blocked = client.post(f"/api/resumes/{resume_id}/approve")
    assert blocked.status_code == 409 and "unsupported" in blocked.json()["detail"]


def test_start_refuses_a_posting_that_is_gone(resume_ready, client: TestClient, fake_web) -> None:
    fake_web.add(URL, text=POSTING, status=404)
    refused = client.post(f"/api/prospects/{resume_ready.prospect_id}/resumes")
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("The posting is no longer online (HTTP 404).")
