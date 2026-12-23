from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from prospectai.paths import AppPaths
from prospectai.schemas.profile import ProfileUpdate
from prospectai.services.preferences import (
    ResearchPreferences,
    load_preferences,
    save_preferences,
)
from prospectai.services.profile_service import ProfileService
from prospectai.services.resume.template import (
    BLOCK_COMMANDS,
    STARTER_SNIPPET,
    TemplateError,
    check_template,
    delete_template,
    find_markers,
    read_main,
    store_template,
    template_info,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 20

BODY = r"""\documentclass{article}
\begin{document}
% prospectai:begin summary
\paSection{Summary}
\paSummary{Hello}
% prospectai:end summary
% prospectai:begin experience
\paSection{Experience}
\paEntry{A}{B}{C}{D}
\paItemsBegin
\paItem{x}
\paItemsEnd
% prospectai:end experience
\end{document}
"""


def tex(body: str = BODY) -> str:
    return STARTER_SNIPPET + "\n" + body


def put(paths: AppPaths, text: str | bytes, name: str = "cv.tex", extra=()):
    data = text.encode("utf-8") if isinstance(text, str) else text
    return store_template(paths, [(name, data), *extra])


def test_valid_template_passes(app_paths: AppPaths) -> None:
    info = put(app_paths, tex())
    assert info.main == "cv.tex" and info.files == ["cv.tex"]
    assert template_info(app_paths) == info
    check = check_template(app_paths)
    assert check.ok, check.problems
    assert check.blocks == ["summary", "experience"]
    assert set(BLOCK_COMMANDS) == {"summary", "experience", "projects", "skills", "education"}


def test_bom_crlf_and_trailing_spaces_are_accepted(app_paths: AppPaths) -> None:
    text = tex().replace("\n", "  \r\n")
    store_template(app_paths, [("cv.tex", b"\xef\xbb\xbf" + text.encode("utf-8"))])
    assert not read_main(app_paths).startswith("\ufeff")
    check = check_template(app_paths)
    assert check.ok, check.problems


def test_unbalanced_marker_reports_its_line(app_paths: AppPaths) -> None:
    put(app_paths, "a\n% prospectai:begin summary\nb\n")
    check = check_template(app_paths)
    assert not check.ok
    assert any(p.line == 2 for p in check.problems)
    with pytest.raises(TemplateError):
        find_markers("% prospectai:begin summary\n% prospectai:begin skills\n")
    with pytest.raises(TemplateError):
        find_markers("% prospectai:begin nonsense\n% prospectai:end nonsense\n")
    with pytest.raises(TemplateError):
        find_markers("% prospectai:end summary\n")
    twice = "% prospectai:begin summary\n% prospectai:end summary\n" * 2
    with pytest.raises(TemplateError) as excinfo:
        find_markers(twice)
    assert excinfo.value.line == 3
    assert find_markers("x\n% prospectai:begin skills\ny\n% prospectai:end skills") == {
        "skills": (2, 4)
    }


def test_missing_command_is_reported(app_paths: AppPaths) -> None:
    text = tex().replace("\\newcommand{\\paItem}[1]{\\item #1}\n", "")
    assert text != tex()
    put(app_paths, text)
    check = check_template(app_paths)
    assert not check.ok
    assert any("\\paItem" in p.message and "\\paItems" not in p.message for p in check.problems)


def test_command_defined_in_cls_sty_and_other_forms(app_paths: AppPaths) -> None:
    cls = "\\def\\paSection#1{#1}\n\\providecommand\\paSummary[1]{#1}\n"
    sty = "\\renewcommand{\\paSkills}[1]{#1}\n% \\newcommand{\\paEntry}[4]{}\n"
    body = "% prospectai:begin summary\n% prospectai:end summary\n"
    body += "% prospectai:begin skills\n% prospectai:end skills\n"
    put(app_paths, body, extra=[("x.cls", cls.encode()), ("y.sty", sty.encode())])
    assert check_template(app_paths).ok
    body += "% prospectai:begin education\n% prospectai:end education\n"
    put(app_paths, body, extra=[("x.cls", cls.encode()), ("y.sty", sty.encode())])
    messages = " ".join(p.message for p in check_template(app_paths).problems)
    assert "\\paEntry" in messages  # commented definition does not count


def test_upload_limits_and_names(app_paths: AppPaths) -> None:
    put(app_paths, tex())
    good = ("cv.tex", b"x")
    bad_sets = [
        [good, ("b.tex", b"x")],
        [("../x.tex", b"x")],
        [("..", b"x")],
        [("a b.tex", b"x")],
        [good, *[(f"f{i}.png", PNG) for i in range(10)]],
        [good, ("fake.png", b"not a png at all")],
        [good, ("fake.jpg", PNG)],
        [good, ("CV.TEX", b"x")],
        [good, ("Logo.png", PNG), ("logo.PNG", PNG)],
        [("cv.tex", b"\xff\xfe bad")],
        [("cv.tex", b"x" * (256 * 1024 + 1))],
        [good, ("big.png", PNG + b"0" * (2 * 1024 * 1024))],
        [good, ("a.txt", b"x")],
        [("a.sty", b"x")],
        [],
        [good, *[(f"p{i}.png", PNG + b"0" * (1_000_000)) for i in range(6)]],
    ]
    for files in bad_sets:
        with pytest.raises(TemplateError):
            store_template(app_paths, files)
    # A refused upload leaves the stored template intact.
    assert "paEntry" in read_main(app_paths)
    siblings = [p.name for p in app_paths.resume_dir.iterdir()]
    assert siblings == ["template"]
    store_template(app_paths, [good, ("p.png", PNG), ("q.jpeg", JPEG)])
    assert template_info(app_paths).files == ["cv.tex", "p.png", "q.jpeg"]


def test_missing_image_is_reported(app_paths: AppPaths) -> None:
    body = tex(
        "\\includegraphics[width=2cm]{photo}\n\\includegraphics{logo.png}\n"
        "\\includegraphics{sub/pic}\n\\includegraphics{missing}\n"
    )
    put(app_paths, body, extra=[("photo.jpg", JPEG), ("logo.png", PNG)])
    check = check_template(app_paths)
    messages = [p.message for p in check.problems]
    assert not any("photo" in m or "logo" in m for m in messages)
    assert any("missing" in m for m in messages)
    assert any("next to the .tex file" in m for m in messages)
    assert all(p.line is not None for p in check.problems)


def test_no_template(app_paths: AppPaths) -> None:
    assert template_info(app_paths) is None
    check = check_template(app_paths)
    assert not check.ok and [p.message for p in check.problems] == ["No template uploaded."]
    put(app_paths, tex())
    delete_template(app_paths)
    assert template_info(app_paths) is None
    delete_template(app_paths)


def test_resume_preferences_default_and_legacy_file(app_paths: AppPaths) -> None:
    app_paths.preferences_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.preferences_file.write_text('{"watch_results": true}', encoding="utf-8")
    prefs = load_preferences(app_paths)
    assert prefs.watch_results and prefs.resume.engine == "pdflatex"
    assert prefs.resume.page_limit == 1
    assert prefs.resume.section_titles["fr"]["experience"] == "Expérience professionnelle"
    assert prefs.resume.section_titles["de"]["skills"] == "Kenntnisse"
    save_preferences(app_paths, ResearchPreferences())
    assert load_preferences(app_paths).resume == prefs.resume


def test_deleting_the_profile_removes_the_resume_folder(
    session: Session, app_paths: AppPaths
) -> None:
    service = ProfileService(session)
    service.update(ProfileUpdate(display_name="Alex Example"))
    put(app_paths, tex())
    assert app_paths.resume_template_dir.is_dir()
    assert service.delete(app_paths)
    assert not app_paths.resume_dir.exists()
