"""The user's own LaTeX résumé template: storage and checks.

The template is stored as uploaded in ``<data root>/resume/template/``. ProspectAI only ever
rebuilds the blocks between ``% prospectai:begin <block>`` and ``% prospectai:end <block>``,
using the fixed ``\\pa*`` commands that the template defines. Uploaded files are untrusted
data: they are validated and never executed.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from prospectai.db.base import utcnow
from prospectai.paths import AppPaths

TEMPLATE_BLOCKS = ("summary", "experience", "projects", "skills", "education")
_ENTRY_COMMANDS = ("paSection", "paEntry", "paItemsBegin", "paItem", "paItemsEnd")
BLOCK_COMMANDS: dict[str, tuple[str, ...]] = {
    "summary": ("paSection", "paSummary"),
    "experience": _ENTRY_COMMANDS,
    "projects": _ENTRY_COMMANDS,
    "skills": ("paSection", "paSkills"),
    "education": _ENTRY_COMMANDS,
}

# An entry can have no organization, dates or place. \paComma writes a comma only between two parts
# that are there: \ifx compares \relax with what follows, which is \relax again for an empty part.
STARTER_SNIPPET = r"""\newcommand{\paSection}[1]{\section*{#1}}
\newcommand{\paSummary}[1]{#1\par}
\newcommand{\paComma}[2]{\ifx\relax#1\relax\else\ifx\relax#2\relax\else, \fi\fi}
\newcommand{\paEntry}[4]{\par\noindent\textbf{#1}\paComma{#1}{#2}#2 \hfill #3\paComma{#3}{#4}#4\par}
\newcommand{\paItemsBegin}{\begin{itemize}}
\newcommand{\paItem}[1]{\item #1}
\newcommand{\paItemsEnd}{\end{itemize}}
\newcommand{\paSkills}[1]{#1\par}
"""

MAX_FILES = 10
MAX_TOTAL_BYTES = 5 * 1024 * 1024
MAX_TEXT_BYTES = 256 * 1024
MAX_IMAGE_BYTES = 2 * 1024 * 1024
TEXT_EXTENSIONS = (".tex", ".cls", ".sty")
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg")
IMAGE_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
MARKER_RE = re.compile(r"^\s*%\s*prospectai:(begin|end)\s+([a-z]+)\s*$")
INCLUDE_RE = re.compile(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}")
META_FILE = ".template.json"


class TemplateError(ValueError):
    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.line = line


@dataclass
class TemplateProblem:
    line: int | None
    message: str


@dataclass
class TemplateCheck:
    ok: bool
    blocks: list[str]
    problems: list[TemplateProblem]


@dataclass
class TemplateInfo:
    files: list[str]
    main: str
    uploaded_at: datetime


def _extension(name: str) -> str:
    return Path(name).suffix.lower()


def _validate(files: list[tuple[str, bytes]]) -> str:
    """Raise TemplateError for any problem. Returns the name of the .tex file."""
    if not files:
        raise TemplateError("No files uploaded.")
    if len(files) > MAX_FILES:
        raise TemplateError(f"At most {MAX_FILES} files are allowed.")
    if sum(len(data) for _, data in files) > MAX_TOTAL_BYTES:
        raise TemplateError("The files together may be at most 5 MB.")
    seen: set[str] = set()
    main: list[str] = []
    for name, data in files:
        if name in (".", "..") or not NAME_RE.match(name):
            raise TemplateError(f"File name not allowed: {name!r}. Use letters, digits, . _ -")
        if name.lower() in seen:
            raise TemplateError(f"Duplicate file name: {name}")
        seen.add(name.lower())
        extension = _extension(name)
        if extension in TEXT_EXTENSIONS:
            if len(data) > MAX_TEXT_BYTES:
                raise TemplateError(f"{name} is larger than 256 KB.")
            try:
                data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise TemplateError(f"{name} is not valid UTF-8.") from exc
            if extension == ".tex":
                main.append(name)
        elif extension in IMAGE_EXTENSIONS:
            if len(data) > MAX_IMAGE_BYTES:
                raise TemplateError(f"{name} is larger than 2 MB.")
            if not data.startswith(IMAGE_MAGIC[extension]):
                raise TemplateError(f"{name} is not a valid image of that type.")
        else:
            raise TemplateError(f"{name}: only .tex, .cls, .sty, .png and .jpg files are allowed.")
    if len(main) != 1:
        raise TemplateError("Upload exactly one .tex file.")
    return main[0]


def store_template(
    paths: AppPaths, files: list[tuple[str, bytes]], *, demo: bool = False
) -> TemplateInfo:
    """Replace the stored template. A refused upload leaves the old template untouched.

    ``demo`` marks the template as the demo's, so that removing the demo can remove it.
    """
    main = _validate(files)
    uploaded_at = utcnow()
    paths.resume_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    staging = paths.resume_dir / f".template-new-{token}"
    old = paths.resume_dir / f".template-old-{token}"
    target = paths.resume_template_dir
    try:
        staging.mkdir()
        for name, data in files:
            (staging / name).write_bytes(data)
        meta: dict[str, object] = {"main": main, "uploaded_at": uploaded_at.isoformat()}
        if demo:
            meta["demo"] = True
        (staging / META_FILE).write_text(json.dumps(meta), encoding="utf-8")
        if target.exists():
            target.rename(old)
        try:
            staging.rename(target)
        except BaseException:
            if old.exists():
                old.rename(target)
            raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)
    return TemplateInfo(files=sorted(name for name, _ in files), main=main, uploaded_at=uploaded_at)


def template_info(paths: AppPaths) -> TemplateInfo | None:
    folder = paths.resume_template_dir
    try:
        meta = json.loads((folder / META_FILE).read_text(encoding="utf-8"))
        names = sorted(p.name for p in folder.iterdir() if p.is_file() and p.name != META_FILE)
        uploaded_at = datetime.fromisoformat(meta["uploaded_at"])
        main = str(meta["main"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return TemplateInfo(files=names, main=main, uploaded_at=uploaded_at)


def is_demo_template(paths: AppPaths) -> bool:
    try:
        meta = json.loads((paths.resume_template_dir / META_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(meta, dict) and meta.get("demo") is True


def delete_template(paths: AppPaths) -> None:
    if paths.resume_template_dir.exists():
        shutil.rmtree(paths.resume_template_dir, ignore_errors=True)


def read_main(paths: AppPaths) -> str:
    info = template_info(paths)
    if info is None:
        raise TemplateError("No template uploaded.")
    text = (paths.resume_template_dir / info.main).read_bytes().decode("utf-8")
    return text.removeprefix("\ufeff")


def find_markers(tex: str) -> dict[str, tuple[int, int]]:
    """Map each block to its (begin line, end line). Lines are counted from 1."""
    found: dict[str, tuple[int, int]] = {}
    open_block: str | None = None
    open_line = 0
    for number, line in enumerate(tex.splitlines(), start=1):
        match = MARKER_RE.match(line)
        if not match:
            continue
        kind, block = match.groups()
        if block not in TEMPLATE_BLOCKS:
            raise TemplateError(f"Unknown block '{block}'.", number)
        if kind == "begin":
            if open_block is not None:
                raise TemplateError(
                    f"Block '{block}' starts inside block '{open_block}' (line {open_line}).",
                    number,
                )
            if block in found:
                raise TemplateError(f"Block '{block}' appears more than once.", number)
            open_block, open_line = block, number
            found[block] = (number, number)
        else:
            if open_block is None:
                raise TemplateError(f"End of block '{block}' without a beginning.", number)
            if block != open_block:
                raise TemplateError(
                    f"End of block '{block}' but block '{open_block}' is open (line {open_line}).",
                    number,
                )
            found[block] = (open_line, number)
            open_block = None
    if open_block is not None:
        raise TemplateError(f"Block '{open_block}' is never ended.", open_line)
    return found


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("%")


def _definitions(text: str) -> set[str]:
    defined: set[str] = set()
    pattern = re.compile(
        r"\\(?:newcommand|renewcommand|providecommand)\s*\*?\s*\{?\s*\\([A-Za-z]+)"
        r"|\\def\s*\\([A-Za-z]+)"
    )
    for line in text.splitlines():
        if _is_comment(line):
            continue
        for match in pattern.finditer(line):
            defined.add(match.group(1) or match.group(2))
    return defined


def check_template(paths: AppPaths) -> TemplateCheck:
    info = template_info(paths)
    if info is None:
        return TemplateCheck(False, [], [TemplateProblem(None, "No template uploaded.")])
    folder = paths.resume_template_dir
    problems: list[TemplateProblem] = []
    try:
        tex = read_main(paths)
    except (OSError, UnicodeDecodeError):
        return TemplateCheck(False, [], [TemplateProblem(None, "The template cannot be read.")])

    blocks: list[str] = []
    markers: dict[str, tuple[int, int]] = {}
    try:
        markers = find_markers(tex)
        blocks = sorted(markers, key=lambda block: markers[block][0])
    except TemplateError as exc:
        problems.append(TemplateProblem(exc.line, str(exc)))

    defined: set[str] = set()
    for name in info.files:
        if _extension(name) in TEXT_EXTENSIONS:
            text = tex if name == info.main else (folder / name).read_text(encoding="utf-8")
            defined |= _definitions(text)
    for block in blocks:
        for command in BLOCK_COMMANDS[block]:
            if command not in defined:
                problems.append(
                    TemplateProblem(
                        markers[block][0],
                        f"Block '{block}' needs the command \\{command}, which is not defined "
                        "in the template.",
                    )
                )

    stored = {name for name in info.files}
    for number, line in enumerate(tex.splitlines(), start=1):
        if _is_comment(line):
            continue
        for match in INCLUDE_RE.finditer(line):
            image = match.group(1).strip()
            if "/" in image or "\\" in image:
                problems.append(
                    TemplateProblem(
                        number, f"Image '{image}': Images must sit next to the .tex file."
                    )
                )
            elif not any(image + suffix in stored for suffix in ("", *IMAGE_EXTENSIONS)):
                problems.append(TemplateProblem(number, f"Image '{image}' was not uploaded."))
    return TemplateCheck(ok=not problems, blocks=blocks, problems=problems)
