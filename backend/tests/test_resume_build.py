import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from prospectai.paths import AppPaths
from prospectai.services.normalize import sha256_text
from prospectai.services.preferences import ResumePreferences
from prospectai.services.resume import build
from prospectai.services.resume.build import (
    BuildResult,
    compile_tex,
    engine_command,
    find_engine,
    is_miktex,
    write_output,
    zip_sources,
)
from tests.conftest import make_pdf

ENGINE = Path("C:/tex/pdflatex.exe")


class FakeRunner:
    def __init__(self, *, pages=1, log="all fine", exit_code=0, raises=None, version=""):
        self.calls: list[tuple[list[str], dict]] = []
        self.pages, self.log, self.exit_code = pages, log, exit_code
        self.raises, self.version = raises, version

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if args[-1] == "--version":
            return subprocess.CompletedProcess(args, 0, self.version, "")
        if self.raises:
            raise self.raises
        cwd = Path(kwargs["cwd"])
        (cwd / "resume.pdf").write_bytes(make_pdf("Hello", pages=self.pages))
        (cwd / "resume.log").write_text(self.log, encoding="utf-8")
        return subprocess.CompletedProcess(args, self.exit_code, "", "")

    @property
    def engine_calls(self):
        return [c for c in self.calls if c[0][-1] != "--version"]


@pytest.fixture
def prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(build, "find_engine", lambda p: ENGINE)
    return ResumePreferences()


def lock(patch: pytest.MonkeyPatch, path: Path) -> None:
    """As on Windows while another program has the file open: it can be read, but not replaced,
    renamed or deleted."""
    replace, unlink = os.replace, Path.unlink

    def check(*paths) -> None:
        if path in [Path(item) for item in paths]:
            raise PermissionError(13, "The process cannot access the file", str(path))

    def locked_replace(source, target) -> None:
        check(source, target)
        replace(source, target)

    def locked_unlink(self: Path, missing_ok: bool = False) -> None:
        check(self)
        unlink(self, missing_ok=missing_ok)

    patch.setattr(build.os, "replace", locked_replace)
    patch.setattr(Path, "unlink", locked_unlink)


def cannot_delete(patch: pytest.MonkeyPatch, path: Path) -> None:
    unlink = Path.unlink

    def refusing_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == path:
            raise PermissionError(13, "The process cannot access the file", str(path))
        unlink(self, missing_ok=missing_ok)

    patch.setattr(Path, "unlink", refusing_unlink)


def put_template(paths: AppPaths, files: dict[str, bytes]) -> None:
    folder = paths.resume_template_dir
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    (folder / ".template.json").write_text(
        json.dumps({"main": "cv.tex", "uploaded_at": "2026-12-22T10:00:00+00:00"})
    )


def test_texlive_command_disables_shell_escape():
    cmd = engine_command(ENGINE, "resume.tex", miktex=False)
    assert cmd == [
        str(ENGINE),
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        "resume.tex",
    ]


def test_miktex_command_disables_write18_and_installer():
    cmd = engine_command(ENGINE, "resume.tex", miktex=True)
    assert "--disable-write18" in cmd and "--disable-installer" in cmd
    assert cmd[-1] == "resume.tex"


def test_is_miktex_detection():
    assert is_miktex(ENGINE, FakeRunner(version="MiKTeX-pdfTeX 4.0"))
    assert not is_miktex(ENGINE, FakeRunner(version="pdfTeX 3.14 (TeX Live)"))
    assert not is_miktex(ENGINE, _boom)


def _boom(*a, **k):
    raise OSError("nope")


def test_environment_restricts_file_access(app_paths, prefs):
    runner = FakeRunner()
    result = compile_tex(app_paths, "x", prefs, runner=runner)
    assert result.ok
    args, kwargs = runner.engine_calls[0]
    assert kwargs["env"]["openin_any"] == "p"
    assert kwargs["env"]["openout_any"] == "p"
    assert kwargs["env"]["shell_escape"] == "f"
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["timeout"] == 60
    assert not kwargs.get("text") and not kwargs.get("capture_output")
    assert kwargs["stdout"] == subprocess.DEVNULL and kwargs["stderr"] == subprocess.DEVNULL
    assert args[-1] == "resume.tex"
    assert "shell" not in kwargs


def test_rerun_happens_at_most_once(app_paths, prefs):
    runner = FakeRunner(log="Rerun to get cross-references right.")
    compile_tex(app_paths, "x", prefs, runner=runner)
    assert len(runner.engine_calls) == 2
    runner = FakeRunner()
    compile_tex(app_paths, "x", prefs, runner=runner)
    assert len(runner.engine_calls) == 1


def test_timeout_is_reported(app_paths, prefs):
    runner = FakeRunner(raises=subprocess.TimeoutExpired("pdflatex", 60))
    result = compile_tex(app_paths, "my tex", prefs, runner=runner)
    assert not result.ok and result.pdf is None
    assert result.tex == "my tex"
    assert "longer than 60 seconds" in result.message


def test_unexpected_runner_exception_is_reported(app_paths, prefs):
    err = UnicodeDecodeError("cp1252", b"\x81", 0, 1, "undefined")
    result = compile_tex(app_paths, "Ā", prefs, runner=FakeRunner(raises=err))
    assert not result.ok and result.tex == "Ā"
    assert result.message == "The TeX engine stopped with an error. See the log."


def test_engine_error_keeps_tex_and_log(app_paths, prefs):
    runner = FakeRunner(exit_code=1, log="line\n! Undefined control sequence.")
    result = compile_tex(app_paths, "bad", prefs, runner=runner)
    assert not result.ok and result.tex == "bad"
    assert "Undefined control sequence" in result.log_excerpt
    assert result.message == "The TeX engine stopped with an error. See the log."


def test_temp_folder_is_removed(app_paths, prefs):
    compile_tex(app_paths, "x", prefs, runner=FakeRunner())
    assert list(app_paths.cache_dir.iterdir()) == []


def test_page_count(app_paths, prefs):
    result = compile_tex(app_paths, "x", prefs, runner=FakeRunner(pages=2))
    assert result.pages == 2 and result.message == "Built resume.pdf (2 pages)."


def test_template_files_copied_without_metadata(app_paths, prefs):
    put_template(app_paths, {"cv.tex": b"old", "my.cls": b"cls"})
    seen = {}

    class Spy(FakeRunner):
        def __call__(self, args, **kwargs):
            if args[-1] != "--version":
                seen["files"] = sorted(p.name for p in Path(kwargs["cwd"]).iterdir())
                seen["tex"] = (Path(kwargs["cwd"]) / "resume.tex").read_text(encoding="utf-8")
            return super().__call__(args, **kwargs)

    compile_tex(app_paths, "Génie", prefs, runner=Spy())
    assert seen["files"] == ["cv.tex", "my.cls", "resume.tex"]
    assert seen["tex"] == "Génie"


def test_unreadable_pdf(app_paths, prefs):
    class Bad(FakeRunner):
        def __call__(self, args, **kwargs):
            done = super().__call__(args, **kwargs)
            if args[-1] != "--version":
                (Path(kwargs["cwd"]) / "resume.pdf").write_bytes(b"not a pdf")
            return done

    result = compile_tex(app_paths, "x", prefs, runner=Bad())
    assert not result.ok and result.message == "The PDF could not be read."


def test_no_engine(app_paths, monkeypatch):
    monkeypatch.setattr(build, "find_engine", lambda p: None)
    result = compile_tex(app_paths, "x", ResumePreferences(), runner=FakeRunner())
    assert not result.ok and result.pdf is None
    assert result.message.startswith("No TeX engine found.")


def test_runner_oserror_means_no_engine(app_paths, prefs):
    result = compile_tex(app_paths, "x", prefs, runner=FakeRunner(raises=FileNotFoundError()))
    assert not result.ok and result.message.startswith("No TeX engine found.")


def test_find_engine(tmp_path, monkeypatch):
    exe = tmp_path / "pdflatex.exe"
    exe.write_bytes(b"")
    assert find_engine(ResumePreferences(engine_path=str(exe))) == exe
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert find_engine(ResumePreferences(engine="xelatex", engine_path=str(exe))) is None
    monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")
    assert find_engine(ResumePreferences()) == Path("/bin/pdflatex")


def test_data_folder_with_spaces(tmp_path, monkeypatch):
    paths = AppPaths((tmp_path / "my data").resolve(), (tmp_path / "ex change").resolve())
    monkeypatch.setattr(build, "find_engine", lambda p: ENGINE)
    runner = FakeRunner()
    assert compile_tex(paths, "x", ResumePreferences(), runner=runner).ok
    args, kwargs = runner.engine_calls[0]
    assert isinstance(args, list) and args[-1] == "resume.tex"
    assert " " in str(kwargs["cwd"])


def test_failed_write_keeps_the_old_pdf(app_paths, monkeypatch):
    old = make_pdf("old")
    folder = write_output(app_paths, 7, BuildResult(True, "old", old, 1, "Built.", ""))
    write = Path.write_bytes

    def disk_full(path: Path, data: bytes) -> int:
        if path.name.startswith("resume.pdf"):
            write(path, data[: len(data) // 2])
            raise OSError("No space left on device")
        return write(path, data)

    monkeypatch.setattr(Path, "write_bytes", disk_full)
    with pytest.raises(OSError, match="No space left"):
        write_output(app_paths, 7, BuildResult(True, "new", make_pdf("new"), 1, "Built.", ""))

    assert (folder / "resume.pdf").read_bytes() == old
    assert sorted(item.name for item in folder.iterdir()) == [
        "build.log",
        "resume.pdf",
        "resume.tex",
    ]


NAMES = ["build.log", "resume.pdf", "resume.tex"]


def content(folder: Path) -> dict[str, bytes]:
    return {item.name: item.read_bytes() for item in folder.iterdir()}


def result(name: str, *, pdf: bool = True, tex: str | None = None) -> BuildResult:
    return BuildResult(pdf, tex or name, make_pdf(name) if pdf else None, 1, f"Built {name}.", "")


@pytest.mark.skipif(os.name != "nt", reason="Only Windows refuses to replace an open file.")
@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("pdf", [True, False])
def test_file_that_is_really_open(app_paths, name, pdf):
    folder = write_output(app_paths, 7, result("old"))
    old = content(folder)
    with (folder / name).open("rb"), pytest.raises(PermissionError):
        write_output(app_paths, 7, result("new", pdf=pdf))
    assert content(folder) == old
    write_output(app_paths, 7, result("new", pdf=pdf))
    assert sorted(content(folder)) == (NAMES if pdf else ["build.log", "resume.tex"])


class Crash(BaseException):
    """The computer goes off: nothing is cleaned up."""


@pytest.mark.parametrize("step", range(10))
@pytest.mark.parametrize("tex", ["old", "crashed"])
@pytest.mark.parametrize("pdf", [True, False])
def test_crash_while_saving_is_undone_by_the_next_build(app_paths, monkeypatch, step, tex, pdf):
    """The same LaTeX source is often built again, so it alone cannot tell two builds apart."""
    folder = write_output(app_paths, 7, result("old"))
    old, row = content(folder), {"tex": sha256_text("old")}
    replace, unlink, write, done = os.replace, Path.unlink, Path.write_bytes, []

    def alive() -> None:
        if len(done) >= step:
            raise Crash
        done.append(1)

    def dying_replace(source, target) -> None:
        alive()
        replace(source, target)

    def dying_unlink(self: Path, missing_ok: bool = False) -> None:
        alive()
        unlink(self, missing_ok=missing_ok)

    def dying_write(self: Path, data: bytes) -> int:
        try:
            alive()
        except Crash:
            write(self, data[: len(data) // 2])
            raise
        return write(self, data)

    crashed = False
    with monkeypatch.context() as patch:
        patch.setattr(build.os, "replace", dying_replace)
        patch.setattr(Path, "unlink", dying_unlink)
        patch.setattr(Path, "write_bytes", dying_write)
        try:
            write_output(
                app_paths,
                7,
                result("crashed", pdf=pdf, tex=tex),
                store=lambda: row.update(tex=sha256_text(tex) if pdf else None),
                stored_tex=row["tex"],
            )
        except Crash:
            crashed = True
    # Writes: the new files and the kept ones. Then the kept ones and three changes take effect,
    # and the kept ones go.
    assert crashed == (step < (9 if pdf else 8))
    complete = content(folder)
    complete.pop(build.KEPT_NAME, None)
    # A crash behind the last change: the row is stored, only the kept files are still there.
    stored = not crashed or (pdf and step == 8 and tex != "old")

    # The next build cannot be stored. What is left is one whole build, never parts of two.
    def fail() -> None:
        raise RuntimeError("not stored")

    with pytest.raises(RuntimeError):
        write_output(app_paths, 7, result("failed"), store=fail, stored_tex=row["tex"])
    assert content(folder) == (complete if stored else old)

    write_output(app_paths, 7, result("new"))
    assert sorted(content(folder)) == NAMES and content(folder)["resume.tex"] == b"new"


@pytest.mark.parametrize("pdf", [True, False])
def test_kept_files_that_cannot_be_deleted_never_come_back(app_paths, monkeypatch, pdf):
    """Build B was saved, but the files of A stayed next to it. A failing build C must not take
    them for the last ones, and the LaTeX source of A and B is the same."""
    row = {"tex": sha256_text("same")}
    folder = write_output(app_paths, 7, result("A", tex="same"), store=lambda: None)
    with monkeypatch.context() as patch:
        cannot_delete(patch, folder / build.KEPT_NAME)
        write_output(
            app_paths,
            7,
            result("B", tex="same", pdf=pdf),
            store=lambda: None,
            stored_tex=row["tex"],
        )
    second = content(folder)
    second.pop(build.KEPT_NAME, None)
    assert ("resume.pdf" in second) is pdf

    def fail() -> None:
        raise RuntimeError("not stored")

    with pytest.raises(RuntimeError):
        write_output(app_paths, 7, result("C", tex="same"), store=fail, stored_tex=row["tex"])
    assert content(folder) == second


def test_damaged_kept_files_do_not_stop_the_next_build(app_paths):
    """After a power cut the file with the old ones can be empty."""
    folder = write_output(app_paths, 7, result("old"))
    (folder / build.KEPT_NAME).write_bytes(b"")
    write_output(app_paths, 7, result("new"))
    assert sorted(content(folder)) == NAMES and content(folder)["resume.tex"] == b"new"


def test_files_come_back_when_the_result_cannot_be_stored(app_paths):
    folder = app_paths.resume_output_dir / "7"

    def fail() -> None:
        assert content(folder)["resume.tex"] == b"new"
        raise RuntimeError("not stored")

    with pytest.raises(RuntimeError):
        write_output(app_paths, 7, result("new"), store=fail)
    assert content(folder) == {}
    write_output(app_paths, 7, result("old", pdf=False))
    old = content(folder)
    with pytest.raises(RuntimeError):
        write_output(app_paths, 7, result("new"), store=fail)
    assert content(folder) == old


def test_write_output_and_zip(app_paths):
    put_template(
        app_paths, {"cv.tex": b"unfilled", "my.cls": b"c", "logo.png": b"p", "notes.txt": b"n"}
    )
    ok = BuildResult(True, "filled", make_pdf("x"), 1, "Built resume.pdf (1 pages).", "log")
    folder = write_output(app_paths, 7, ok)
    assert (folder / "resume.pdf").is_file() and (folder / "build.log").is_file()
    failed = BuildResult(False, "filled2", None, None, "boom", "tail")
    write_output(app_paths, 7, failed)
    assert not (folder / "resume.pdf").exists()
    assert (folder / "resume.tex").read_text(encoding="utf-8") == "filled2"
    import io

    names = zipfile.ZipFile(io.BytesIO(zip_sources(app_paths, 7))).namelist()
    assert sorted(names) == ["logo.png", "my.cls", "resume.tex"]
    with pytest.raises(FileNotFoundError):
        zip_sources(app_paths, 99)


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no TeX engine installed")
def test_real_entries_have_no_comma_before_an_empty_part(app_paths):
    import io

    from pypdf import PdfReader

    from prospectai.db.models import FactEntry
    from prospectai.services.resume.latex import entry_line
    from prospectai.services.resume.template import STARTER_SNIPPET

    entries = {
        ("Engineer", "Example Labs", "2021 - 2024", "Berlin"): (
            "Engineer, Example Labs 2021 - 2024, Berlin"
        ),
        ("Engineer", "Example Labs", "2021 - 2024", None): "Engineer, Example Labs 2021 - 2024",
        ("Engineer", "Example Labs", None, "Berlin"): "Engineer, Example Labs Berlin",
        ("Engineer", None, "2021 - 2024", "Berlin"): "Engineer 2021 - 2024, Berlin",
        ("Engineer", None, None, None): "Engineer",
        ("Engineer", "& Co", "{2021}", "#1, Berlin"): "Engineer, & Co {2021}, #1, Berlin",
    }
    lines = [
        entry_line(FactEntry(title=title, organization=company, dates_text=dates, location=place))
        for title, company, dates, place in entries
    ]
    tex = (
        f"\\documentclass{{article}}\n\\usepackage[T1]{{fontenc}}\n{STARTER_SNIPPET}"
        "\\pagestyle{empty}\n\\begin{document}\n" + "\n".join(lines) + "\n\\end{document}\n"
    )
    result = compile_tex(app_paths, tex, ResumePreferences())
    assert result.ok, result.log_excerpt
    shown = PdfReader(io.BytesIO(result.pdf)).pages[0].extract_text().splitlines()
    assert [" ".join(line.split()) for line in shown] == list(entries.values())


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no TeX engine installed")
def test_real_compile_with_accents(app_paths):
    import io

    from pypdf import PdfReader

    tex = (
        "\\documentclass{article}\n\\usepackage[T1]{fontenc}\n"
        "\\usepackage[utf8]{inputenc}\n\\begin{document}\nGénie civil\n\\end{document}\n"
    )
    result = compile_tex(app_paths, tex, ResumePreferences())
    assert result.ok, result.log_excerpt
    text = PdfReader(io.BytesIO(result.pdf)).pages[0].extract_text()
    assert "Génie" in text
