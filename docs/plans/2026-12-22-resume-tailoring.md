# Tailored résumés implementation plan

> Work task by task, in order. Steps use checkboxes (`- [ ]`); tick them as you go.

**Goal:** Build Phase 6: a fact bank (CV, GitHub, pasted portfolio, manual), the user's LaTeX
template with safe builds, and per-job résumés written by Claude from cited facts, checked
locally, reviewed, edited and tracked.

**Architecture:** A new `prospectai.services.resume` package holds all business logic (no
FastAPI imports). Writer and reviewer runs reuse the research-run machinery (task files,
prompts, Claude Code runner, result import) exactly as the Email Writer does. Two thin routers
(`api/facts.py`, `api/resumes.py`) and four frontend pages sit on top.

**Tech stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2, httpx through
`SafeHttpClient`, pypdf; React 19, TypeScript, Vite, Vitest. No new dependencies.

**Spec:** [docs/specs/2026-12-22-resume-tailoring-design.md](../specs/2026-12-22-resume-tailoring-design.md)

## Global constraints

* Fictional data only in code, tests and docs ("Alex Example", "Sam Sample", `example.com`,
  GitHub user `alex-example`). Run `python scripts/privacy_audit.py` before each commit.
* All runtime files under `AppPaths` (new `resume_dir`); never inside the repo.
* Services never import FastAPI. Routers stay thin; dependencies via `api/deps.py`.
* Datetimes are timezone-aware UTC (`prospectai.db.base.utcnow`).
* Enum changes need hand-written CHECK constraint changes in the migration
  (`tests/test_migrations.py` must pass).
* Claude only through the user's Claude mode. Writer and reviewer: Claude Code with
  `--tools ""`, no `--allowedTools`, `--max-turns` ≤ 3 (`DRAFT_MAX_TURNS`).
* GitHub: no token, host `api.github.com` only, allowance read from `X-RateLimit-Remaining`
  and `X-RateLimit-Reset`; stop at 0. No hardcoded quota.
* Limits from the spec: statement ≤ 500 chars; portfolio paste ≤ 50 KB; README ≤ 64 KB,
  first paragraph ≤ 500 chars; `.tex`/`.cls`/`.sty` ≤ 256 KB; images ≤ 2 MB; ≤ 10 template
  files, ≤ 5 MB in total; names `[A-Za-z0-9._-]`; bullets ≤ 6 per entry, ≤ 220 chars;
  summary ≤ 400 chars; skills ≤ 20; requirements ≤ 30 of ≤ 300 chars; posting excerpt
  ≤ 4000 chars; selection ≤ 40 statements and ≤ 12 entries; reviewer reason ≤ 300 chars;
  compile timeout 60 s, at most 2 engine runs; page limit default 1, range 1–3.
* Ruff (line length 100) and `ruff format`; `npm run build` must type-check.
* Commits: short plain messages under the repository's configured author, nothing else.

## Review focus

1. **French and German number formats.** "3,5", "1 000", "1.000" and "40 %" in a translated
   bullet must match "3.5", "1000" and "40%" in the facts. Test in Task 16.
2. **Accented text.** "é", "ü", "ß" and "–" must survive escaping and reach the PDF unchanged.
   Tests in Tasks 9 and 10.
3. **Bullet glyphs from PDF CVs.** "" (U+F0B7), "◦", "o " and "➢" must still be read as
   bullets. Test in Task 3.
4. **Windows-edited templates.** A UTF-8 BOM, CRLF line endings and trailing spaces after
   markers must still be recognized. Test in Task 8.
5. **Stale or parallel writer runs.** A second writer run for the same résumé is refused while
   one is pending, and a result arriving after the user edited the résumé never overwrites
   those edits. Test in Task 17.

---

## Step 6.1: fact bank and imports

### Task 1: Data model and migration

**Files:**
- Modify: `backend/src/prospectai/db/enums.py`, `backend/src/prospectai/db/models.py`
- Create: `backend/src/prospectai/migrations/versions/20261222_<rev>_resumes.py`
- Test: `backend/tests/test_migrations.py`, `backend/tests/test_models.py`

**Interfaces:**
- Produces enums: `FactKind` (`job`, `project`, `education`, `certification`, `other`),
  `FactSource` (`cv`, `github`, `portfolio`, `manual`), `FactStatus` (`suggested`,
  `approved`, `rejected`), `ResumeStatus` (`draft`, `approved`, `prepared`, `discarded`),
  `SnapshotMethod` (`page`, `stored`), `ResumeLanguage` (`en`, `fr`, `de`).
  `ResearchAgent.RESUME_WRITER = "resume_writer"`, `ResearchAgent.RESUME_REVIEWER =
  "resume_reviewer"`, `ActivityKind.RESUME_PREPARED = "resume_prepared"`.
- Produces models `FactEntry` (`fact_entries`), `FactStatement` (`fact_statements`),
  `PostingSnapshot` (`posting_snapshots`), `Resume` (`resumes`), and
  `Activity.resume_id: int | None` (FK `resumes.id`, `ON DELETE SET NULL`). Columns exactly as
  in spec §1 and §6. Additionally: `FactEntry.profile_id` (FK, cascade), `FactEntry.key`
  (normalized kind, title and organization, unique with `profile_id`),
  `FactStatement.key` (normalized text, unique with `entry_id`),
  `PostingSnapshot.confirmed_open_at`, `PostingSnapshot.language`,
  `Resume.writer_task_id: str | None`, and `Resume.content_version: int` (starts at 0).
  Every change to content or selection increments it.

- [ ] **Step 1: Write the failing tests**

```python
def test_resume_tables_upgrade_and_downgrade(tmp_path): ...
    # upgrade head: the four tables and activities.resume_id exist; downgrade -1 removes them
def test_enum_checks_accept_new_values(session):
    # insert ResearchRun(agent=RESUME_WRITER) and Activity(kind=RESUME_PREPARED): no IntegrityError
def test_fact_entry_key_is_unique_per_profile(session):
    # second FactEntry with the same key and profile_id -> IntegrityError
```

- [ ] **Step 2: Run** `pytest tests/test_migrations.py tests/test_models.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the enums and models. Generate the revision with
  `alembic revision --autogenerate -m "resumes"` (scratch `PROSPECTAI_DATA_DIR` and
  `PROSPECTAI_EXCHANGE_DIR`), then add by hand the batch-mode CHECK changes for
  `research_runs.agent` and `activities.kind`, as in `20261221_26ed68b7dd57_outreach.py`.
- [ ] **Step 4: Run** the same tests and the existing drift test. Expected: PASS, and
  autogenerate finds no difference.
- [ ] **Step 5: Commit** `Add resume tables`.

### Task 2: Fact service

**Files:**
- Create: `backend/src/prospectai/services/resume/__init__.py`, `.../services/resume/facts.py`
- Modify: `backend/src/prospectai/services/cv_extraction.py` (public `find_skills`)
- Test: `backend/tests/test_facts.py`

**Interfaces:**
- `cv_extraction.find_skills(text: str) -> list[str]`: canonical names, in order of first
  appearance, using `_SKILL_PATTERNS`.
- `facts.FactError(ValueError)`, `facts.FactNotFoundError(FactError)`.
- `@dataclass SuggestedStatement(text: str, source_excerpt: str | None = None)`.
- `@dataclass SuggestedEntry(kind: FactKind, title: str, source: FactSource,
  source_ref: str | None, organization: str | None = None, location: str | None = None,
  dates_text: str | None = None, url: str | None = None,
  technologies: list[str] = [], statements: list[SuggestedStatement] = [])`.
- `@dataclass ImportReport(entries_added: int, statements_added: int, skipped: int)`.
- `entry_key(kind, title, organization) -> str` and `statement_key(text) -> str`: casefold,
  accents removed, punctuation and whitespace collapsed.
- `add_suggestions(session, profile: UserProfile, items: list[SuggestedEntry]) -> ImportReport`
- `add_entry(session, profile, data: EntryIn) -> FactEntry` (manual, approved)
- `update_entry(session, entry, data: EntryUpdate) -> FactEntry`
- `add_statement(session, entry, data: StatementIn) -> FactStatement` (manual, approved)
- `update_statement(session, statement, data: StatementUpdate) -> FactStatement`
- `set_status(session, fact: FactEntry | FactStatement, status: FactStatus) -> None`
- `delete_fact(session, fact) -> None`
- `approved_statements(session, profile_id: int) -> list[FactStatement]`: approved
  statements whose entry is approved, with the entry loaded.
- `approved_skills(session, profile) -> set[str]`: profile skills plus the technologies of
  approved facts, casefolded.
- `EntryIn`, `EntryUpdate`, `StatementIn` and `StatementUpdate` live in
  `schemas/facts.py`, created in this task with the limits from spec §1.

- [ ] **Step 1: Write the failing tests**

```python
def test_suggestions_are_added_once(session, profile):
    # same SuggestedEntry twice -> second report: entries_added == 0, skipped == 1
def test_rejected_suggestion_is_not_suggested_again(session, profile): ...
def test_reimport_never_changes_an_edited_fact(session, profile):
    # update_statement(...) then add_suggestions with the original text -> text unchanged, edited True
def test_only_approved_statements_of_approved_entries_are_usable(session, profile):
    # statement approved under a suggested entry -> not in approved_statements()
def test_technologies_are_detected_from_text(session, profile):
    # add_statement(text="Built APIs with FastAPI and PostgreSQL") -> technologies == ["FastAPI", "PostgreSQL"]
def test_statement_text_limit(session, profile):  # 501 characters -> ValidationError
```

- [ ] **Step 2: Run** `pytest tests/test_facts.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `facts.py` and `find_skills`. Editing sets `edited=True`; manual
  facts are created `approved`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Add fact bank service`.

### Task 3: CV import

**Files:** Create `.../services/resume/import_cv.py`. Test `backend/tests/test_fact_imports.py`.

**Interfaces:**
- `split_cv(text: str) -> list[SuggestedEntry]` (source `cv`; `source_ref` is the trimmed
  original line).
- Headings, matched case-insensitively on a short line of their own: `HEADINGS: dict[FactKind,
  tuple[str, ...]]` for en, fr and de (Experience / Work experience / Expérience
  professionnelle / Berufserfahrung → `job`; Projects / Projets / Projekte → `project`;
  Education / Formation / Ausbildung / Studium → `education`; Certifications / Zertifikate →
  `certification`). Other headings end the current section.
- A date pattern `DATE_RANGE` covers "Jan 2023 – Present", "2021–2023",
  "03/2022 - aujourd'hui", "seit 2022" and "2020 – heute". A non-bullet line with a date range
  starts an entry. Title and organization are split on " at ", " @ ", " | ", " – " and
  " - ". `dates_text` is the matched text, unchanged.
- Bullet markers: `•`, `-`, `–`, `*`, `▪`, `●`, `◦`, `➢`, `` (U+F0B7), `o ` and `1.`.

- [ ] **Step 1: Write the failing tests**

```python
def test_english_cv_is_split_into_entries_and_statements():
    # fictional CV: "Backend Engineer at Example Labs  2021 – Present" + 2 bullets
    # -> one job entry, organization "Example Labs", dates_text "2021 – Present", 2 statements
def test_french_and_german_headings_and_dates(): ...
def test_pdf_bullet_glyphs_are_recognized():  # Review focus 3: "", "◦", "o ", "➢"
def test_contact_lines_are_skipped():
    # lines with alex@example.com, +44 20 7946 0001, linkedin.com/in/... never appear
def test_every_suggestion_keeps_its_line(): ...
```

- [ ] **Step 2: Run** `pytest tests/test_fact_imports.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `split_cv` as a single pass over the lines, tracking the current
  section and entry. A line is a contact line when `prospectai.logging_setup.redact(line) !=
  line`, or when it contains `linkedin.com`, `github.com/` or `http`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Add CV fact import`.

### Task 4: GitHub import

**Files:** Create `.../services/resume/import_github.py`. Test `backend/tests/test_fact_imports.py`.

**Interfaces:**
- `GITHUB_API = "https://api.github.com"`, `USERNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")`.
- `GithubError(ValueError)`; `GithubLimitError(GithubError)` with `reset_at: datetime | None`.
- `@dataclass RepoInfo(name: str, description: str | None, url: str, language: str | None,
  topics: list[str], fork: bool, archived: bool, created_at: datetime, pushed_at: datetime)`.
- `@dataclass Allowance(remaining: int | None, reset_at: datetime | None)`.
- `list_repositories(http: SafeHttpClient, username: str) -> tuple[list[RepoInfo], Allowance]`:
  `GET {GITHUB_API}/users/{username}/repos?type=owner&sort=pushed&per_page=100&page=n`, at
  most 3 pages, header `Accept: application/vnd.github+json`.
- `import_repositories(http, username, names: list[str]) -> tuple[list[SuggestedEntry], Allowance]`:
  one README call per name (`/repos/{username}/{name}/readme`, `Accept:
  application/vnd.github.raw`, `max_bytes=64 * 1024`; a 404 means no README). Entry: kind
  `project`, title = name, url = html_url, technologies = `find_skills` over the language and
  topics, `dates_text` "YYYY" or "YYYY – YYYY" from creation to last push. Statements: the
  description, and the README's first paragraph with markdown removed (≤ 500 chars).
- Every response updates the allowance. With `remaining == 0` the next call raises
  `GithubLimitError`; entries already built are returned by the caller (see Task 6).

- [ ] **Step 1: Write the failing tests** (with `fake_web`)

```python
def test_lists_own_repositories_and_marks_forks(fake_web): ...
def test_import_builds_projects_from_readme(fake_web):
    # README "# Demo\n\nA **small** tool for [parsing](x) logs.\n\nMore" -> statement "A small tool for parsing logs."
def test_stops_when_allowance_is_used(fake_web):
    # first README response has X-RateLimit-Remaining: 0, reset 1767225600 -> GithubLimitError with reset_at
def test_invalid_username_is_refused():  # "../x", "-bad", 40 chars -> GithubError, no request made
def test_only_github_api_is_called(fake_web):  # every URL starts with https://api.github.com/
def test_readme_is_capped(fake_web): ...
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** with `SafeHttpClient.get(..., allow_http=False,
  follow_redirects=False)`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `Add GitHub fact import`.

### Task 5: Portfolio paste

**Files:** Create `.../services/resume/import_portfolio.py`. Test `backend/tests/test_fact_imports.py`.

**Interfaces:**
- `split_portfolio(text: str, url: str) -> list[SuggestedEntry]`. Raises `FactError` for text
  over 50 KB or a URL that is not http(s). Blocks are split on blank lines. A block whose
  first line has ≤ 80 characters and no final full stop, followed by more text, gives a
  `project` entry (source `portfolio`, `source_ref` = url) with one statement. Everything
  else is ignored.

- [ ] **Step 1: Write the failing tests**

```python
def test_title_and_description_blocks_become_projects():
    # "Example Tracker\nA web app that tracks example orders.\n\nHome\n\nContact" -> 1 entry
def test_url_must_be_http():  # "javascript:alert(1)" -> FactError
def test_paste_limit(): ...
```

- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add portfolio fact import`.

### Task 6: Facts API and profile deletion

**Files:**
- Create: `backend/src/prospectai/api/facts.py`
- Modify: `backend/src/prospectai/schemas/facts.py`, `backend/src/prospectai/main.py`,
  `backend/src/prospectai/services/profile_service.py`
- Test: `backend/tests/test_facts_api.py`

**Interfaces:**
- Endpoints from spec §5 (facts). Bodies: `GithubListIn{username}`,
  `GithubImportIn{username, repos: list[str] (≤ 100)}`, `PortfolioImportIn{url, text}`.
  Responses: `FactEntryOut` (entry fields, `statements: list[FactStatementOut]`), and
  `ImportOut{entries_added, statements_added, skipped, stopped_at_limit: bool,
  reset_at: datetime | None}`.
- On `GithubLimitError` during import, what was built so far is saved and
  `stopped_at_limit=True`.
- `ProfileService.delete` also removes facts (cascade), `posting_snapshots` of every
  opportunity with a résumé, and `paths.resume_dir` (added in Task 8; guard with `exists()`).
- Errors: `FactNotFoundError` → 404, `FactError` and `GithubError` → 422,
  `GithubLimitError` while listing → 429 with the reset time in the detail.

- [ ] **Step 1: Write the failing tests**

```python
def test_cv_import_needs_a_cv(onboarded): ...  # 422 with "Upload a CV first."
def test_import_then_approve_and_edit(onboarded, fake_web): ...
def test_github_limit_keeps_partial_import(onboarded, fake_web): ...
def test_profile_deletion_removes_facts(onboarded): ...
def test_requests_need_the_header(client): ...  # 403 without X-ProspectAI-Request
```

- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add facts API`.

### Task 7: Facts page

**Files:**
- Create: `frontend/src/pages/Facts.tsx`, `frontend/src/test/Phase6.test.tsx`
- Modify: `frontend/src/lib/api.ts`, `frontend/src/App.tsx` (route `/profile/facts`),
  `frontend/src/pages/Profile.tsx` (link "Facts for résumés")

**Interfaces:**
- `api.ts` types `FactKind`, `FactSource`, `FactStatus`, `FactStatement`, `FactEntry`,
  `ImportResult`, `GithubRepo`, and functions `facts()`, `addEntry`, `updateEntry`,
  `deleteEntry`, `addStatement`, `updateStatement`, `deleteStatement`,
  `setFactStatus(kind: "entries" | "statements", id, status)`, `importCvFacts()`,
  `listGithubRepos(username)`, `importGithub(username, repos)`,
  `importPortfolio(url, text)`.
- Page: tabs CV / GitHub / Portfolio / By hand; a "Suggestions" list (source, excerpt,
  Approve / Edit / Reject); "Your facts" grouped by entry.

- [ ] **Step 1: Write the failing tests** in `Phase6.test.tsx`: "imports GitHub repos you
  tick", "approves a suggestion", "shows the reset time when GitHub's allowance is used".
- [ ] **Step 2: Run** `npm test -- Phase6`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test` and `npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `Add facts page`.

## Step 6.2: template and build

### Task 8: Paths, preferences and template storage

**Files:**
- Modify: `backend/src/prospectai/paths.py` (add `"resume"` to `DATA_SUBDIRS`;
  `resume_dir`, `resume_template_dir`, `resume_output_dir`),
  `backend/src/prospectai/services/preferences.py`
- Create: `.../services/resume/template.py`
- Test: `backend/tests/test_resume_template.py`

**Interfaces:**
- `ResumePreferences(BaseModel)`: `engine: Literal["pdflatex", "xelatex", "lualatex"] =
  "pdflatex"`, `engine_path: str | None = None`, `page_limit: int = Field(1, ge=1, le=3)`,
  `section_titles: dict[ResumeLanguage, dict[str, str]]` (defaults from spec §2). Field
  `ResearchPreferences.resume: ResumePreferences`.
- `TEMPLATE_BLOCKS = ("summary", "experience", "projects", "skills", "education")`.
- `BLOCK_COMMANDS: dict[str, tuple[str, ...]]`: summary → `paSection`, `paSummary`;
  experience, projects and education → `paSection`, `paEntry`, `paItemsBegin`, `paItem`,
  `paItemsEnd`; skills → `paSection`, `paSkills`.
- `STARTER_SNIPPET: str`, with plain `\newcommand` definitions of all seven commands.
- `TemplateError(ValueError)`. `@dataclass TemplateProblem(line: int | None, message: str)`.
  `@dataclass TemplateCheck(ok: bool, blocks: list[str], problems: list[TemplateProblem])`.
  `@dataclass TemplateInfo(files: list[str], main: str, uploaded_at: datetime)`.
- `store_template(paths, files: list[tuple[str, bytes]]) -> TemplateInfo`: replaces the
  folder. Exactly one `.tex`, limits from the global constraints, PNG/JPEG magic bytes.
- `template_info(paths) -> TemplateInfo | None`, `delete_template(paths) -> None`.
- `read_main(paths) -> str`: decoded UTF-8, BOM removed.
- `find_markers(tex: str) -> dict[str, tuple[int, int]]`: block → (begin line, end line).
  Raises `TemplateError` with the line number when a marker is unbalanced, nested, repeated or
  unknown. Marker regex: `^\s*%\s*prospectai:(begin|end)\s+([a-z]+)\s*$`, applied to
  `str.splitlines()`.
- `check_template(paths) -> TemplateCheck`: markers, a definition of every command the
  present blocks need (`\newcommand{\X}`, `\renewcommand{\X}`, `\providecommand{\X}`,
  `\def\X` in `.tex`, `.cls` and `.sty`), and every `\includegraphics{name}` present.

- [ ] **Step 1: Write the failing tests**

```python
def test_valid_template_passes(app_paths): ...
def test_bom_crlf_and_trailing_spaces_are_accepted(app_paths):  # Review focus 4
def test_unbalanced_marker_reports_its_line(app_paths): ...
def test_missing_command_is_reported(app_paths):  # no \paItem -> problem mentions "\paItem"
def test_upload_limits_and_names(app_paths):  # 2 .tex, "../x.tex", 11 files, fake .png -> TemplateError
def test_missing_image_is_reported(app_paths): ...
```

- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume template storage`.

### Task 9: LaTeX rendering

**Files:** Create `.../services/resume/latex.py`. Test `backend/tests/test_resume_latex.py`.

**Interfaces:**
- `escape(text: str) -> str`: replaces `\` with `\textbackslash{}`, `{` and `}` with `\{`
  and `\}`, `$ & # _ %` with backslash-prefixed forms, `^` with `\textasciicircum{}`, `~`
  with `\textasciitilde{}`; removes control characters; leaves every other Unicode character.
- `safe_url(url: str) -> str | None`: http(s) only; `%`, `#` and `\` escaped for `\url{}`.
- `render_blocks(content: ResumeContent, entries: dict[int, FactEntry], language:
  ResumeLanguage, titles: dict[str, str], blocks: list[str]) -> dict[str, str]`. Entry
  fields come from `FactEntry`; bullets from `content`. `ResumeContent` is defined in Task 15;
  until then the tests build it from a dict.
- `fill_template(tex: str, filled: dict[str, str]) -> str`: replaces the lines between each
  marker pair and keeps the marker lines.

- [ ] **Step 1: Write the failing tests**

```python
def test_special_characters_are_escaped():
    assert escape(r"50% of {x} & $y_1 # \input{/etc/passwd}") == r"50\% of \{x\} \& \$y\_1 \# \textbackslash{}input\{/etc/passwd\}"
def test_write18_is_inert():  # escape(r"\write18{rm -rf x}") contains no unescaped backslash command
def test_accents_are_kept():  # Review focus 2
    assert escape("Génie logiciel – Über Straße") == "Génie logiciel – Über Straße"
def test_only_http_urls(): ...  # "file:///c:/x" and "javascript:x" -> None
def test_fill_keeps_text_outside_markers(): ...
def test_entry_fields_come_from_facts_not_content(): ...
```

- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add LaTeX rendering`.

### Task 10: Build runner

**Files:** Create `.../services/resume/build.py`. Test `backend/tests/test_resume_build.py`.

**Interfaces:**
- `@dataclass BuildResult(ok: bool, tex: str, pdf: bytes | None, pages: int | None,
  message: str, log_excerpt: str)`.
- `find_engine(prefs: ResumePreferences) -> Path | None`: `engine_path` if it names an
  existing file whose stem is the chosen engine, else `shutil.which(prefs.engine)`.
- `engine_command(engine: Path, tex_name: str, *, miktex: bool) -> list[str]`:
  - TeX Live: `[engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error",
    "-file-line-error", tex_name]`
  - MiKTeX: `[engine, "--disable-write18", "--disable-installer", "-interaction=nonstopmode",
    "-halt-on-error", tex_name]`
- `is_miktex(engine: Path, runner) -> bool`: `"MiKTeX"` in the output of `--version`.
- `compile_tex(paths, tex: str, prefs, *, runner=subprocess.run) -> BuildResult`:
  - copies the template folder and `resume.tex` into a new `tempfile.mkdtemp(dir=paths.cache_dir)`;
  - runs with `stdin=DEVNULL`, `timeout=60`, `env` = the current environment plus
    `openin_any="p"`, `openout_any="p"`, `shell_escape="f"`;
  - reruns once if the log contains "Rerun to get";
  - reads `resume.pdf` and counts pages with `count_pages(pdf: bytes) -> int` (pypdf);
  - always removes the temporary folder;
  - without an engine, returns `ok=False` with message "No TeX engine found. Download the
    .tex files and compile them yourself." and `pdf=None`.
- `write_output(paths, resume_id: int, result: BuildResult) -> Path`: writes `resume.tex`,
  `resume.pdf` (if any) and `build.log` (redacted) into `resume_output_dir / str(resume_id)`.
- `zip_sources(paths, resume_id: int) -> bytes`: the `.tex` plus the template files.

- [ ] **Step 1: Write the failing tests** (a fake runner records calls and writes a PDF made
  with `tests.conftest.make_pdf`)

```python
def test_texlive_command_disables_shell_escape(): ...
def test_miktex_command_disables_write18_and_installer(): ...
def test_environment_restricts_file_access(app_paths): ...  # openin_any == "p", stdin DEVNULL, timeout 60
def test_rerun_happens_at_most_once(app_paths): ...
def test_timeout_is_reported(app_paths): ...  # runner raises TimeoutExpired -> ok False, tex kept
def test_temp_folder_is_removed(app_paths): ...
def test_page_count(app_paths): ...  # 2-page fake PDF -> pages == 2
def test_data_folder_with_spaces(tmp_path): ...  # command is a list; no shell
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no TeX engine installed")
def test_real_compile_with_accents(app_paths): ...  # Review focus 2: PDF text contains "Génie"
```

- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS (the real compile is skipped
  without TeX).
- [ ] **Step 5: Commit** `Add resume build runner`.

### Task 11: Template API and Résumé settings

**Files:**
- Create: `backend/src/prospectai/api/resumes.py` (template and settings routes for now)
- Modify: `backend/src/prospectai/main.py`, `frontend/src/lib/api.ts`,
  `frontend/src/pages/Settings.tsx`
- Create: `frontend/src/components/ResumeSettingsCard.tsx`
- Test: `backend/tests/test_resume_api.py`, `frontend/src/test/Phase6.test.tsx`

**Interfaces:**
- `PUT /api/resume/template` (multipart, field `files`, read in chunks with the limits),
  `GET` → `TemplateInfoOut | null`, `DELETE`, `GET /api/resume/template/check` →
  `TemplateCheckOut`, `GET /api/resume/template/snippet` → `{snippet}`,
  `GET`/`PUT /api/resume/settings` → `ResumeSettingsOut{engine, engine_path, engine_found:
  bool, page_limit, section_titles}`.
- Frontend: `api.resumeTemplate()`, `uploadResumeTemplate(files: File[])`,
  `deleteResumeTemplate()`, `checkResumeTemplate()`, `resumeSnippet()`, `resumeSettings()`,
  `saveResumeSettings(...)`. The card sits after the outreach card, with anchor `#resume`.

- [ ] **Step 1: Write the failing tests:** upload and check round trip; an oversized file
  gives 413; settings validation (page limit 4 → 422); the card shows problems with line
  numbers and copies the snippet.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume template settings`.

## Step 6.3: writer, checks and editor

### Task 12: Posting copy and re-check

**Files:** Create `.../services/resume/postings.py`. Test `backend/tests/test_resume_postings.py`.

**Interfaces:**
- `PostingError(ValueError)`.
- `@dataclass PostingCheck(snapshot: PostingSnapshot, needs_confirmation: bool)`.
- `recheck_posting(session, http, robots: RobotsCache, opportunity: Opportunity, *, now:
  datetime) -> PostingCheck`:
  - refuses with "The deadline for this posting has passed." when `deadline_at < now`;
  - reads `opportunity.url` (robots allowed, `parse_page`). At least 200 characters of text
    gives method `page`; anything else gives method `stored`, using title, description and
    requirements text, with `needs_confirmation=True`;
  - snapshot text = title, organization, URL and text; `sha256` over the UTF-8 text;
  - reuses the latest snapshot of the opportunity when its hash is equal.
- `confirm_open(session, snapshot, now) -> None` sets `confirmed_open_at`.

- [ ] **Step 1: Write the failing tests:** page snapshot; stored fallback needs confirmation;
  deadline refusal; unchanged hash reuses the snapshot; a changed hash creates a new one;
  robots-disallowed falls back to stored.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add posting copies`.

### Task 13: Requirements and language

**Files:** Create `.../services/resume/requirements.py`. Test `backend/tests/test_resume_requirements.py`.

**Interfaces:**
- `@dataclass Requirement(kind: Literal["required", "responsibility", "preferred", "other"],
  text: str)`.
- `extract_requirements(text: str) -> list[Requirement]`: at most 30, each ≤ 300 chars. Kind
  comes from the nearest heading (`SECTION_CUES` for en, fr and de, spec §3.2), else from cue
  words in the clause ("must", "required", "exigé", "zwingend" → required; "nice to have",
  "un plus", "wünschenswert" → preferred). Clauses are split on line breaks and bullets.
- `detect_language(text: str) -> ResumeLanguage`: counts of the 30 most common stop words per
  language; the winner needs at least 1.5 times the runner-up's count, else `en`.

- [ ] **Step 1: Write the failing tests:** English, French and German postings (fictional
  "Example Robotics GmbH" and similar) give the expected kinds; language detection for each;
  short or mixed text gives `en`; at most 30 items.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add posting requirements`.

### Task 14: Fact selection

**Files:** Create `.../services/resume/selection.py`. Test `backend/tests/test_resume_selection.py`.

**Interfaces:**
- `@dataclass Selection(entry_ids: list[int], statement_ids: list[int])`.
- `select_facts(statements: list[FactStatement], requirements: list[Requirement], *,
  education_entries: list[FactEntry], max_statements: int = 40, max_entries: int = 12) ->
  Selection`. Score per statement = Σ over requirements of weight (3/2/1/0 for
  required/responsibility/preferred/other) × (shared technologies × 2 + shared normalized
  words of 4+ letters). Ties are broken by entry order, then statement order. The entries of
  the selected statements, capped at 12, keep their order; education entries are always
  added.

- [ ] **Step 1: Write the failing tests:** the most relevant first; caps respected; education
  always included; facts with no overlap are left out when over the cap.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add fact selection`.

### Task 15: Writer task, schemas and run integration

**Files:**
- Create: `backend/src/prospectai/schemas/resume.py`, `.../services/resume/writer.py`,
  `backend/src/prospectai/agents/resume_writer.md`
- Modify: `services/run_prompts.py`, `services/claude_runner.py`, `services/exchange_files.py`,
  `agents/procedure.md`
- Test: `backend/tests/test_resume_writer.py`

**Interfaces:**
- Schemas (Pydantic, `extra="forbid"` on results): `ResumeTask` (format
  `prospectai.resume_task.v1`, `task_id`, `created_at`, `agent="resume_writer"`, `demo`,
  `resume_id`, `language`, `blocks`, `limits: TaskLimits`, `posting: TaskPosting`,
  `requirements: list[TaskRequirement{id "R1"…, kind, text}]`, `entries: list[TaskEntry{id
  "E1"…, kind, title, organization, dates, location, technologies}]`, `facts:
  list[TaskFact{id "F1"…, entry, text, technologies}]`, `skills`, `rules: list[str]`,
  `id_map: dict[str, int]`, `output`). `ResumeResult` (format
  `prospectai.resume_result.v1`, `task_id`, `status: Literal["ok", "declined"]`,
  `decline_reason`, `summary: ResultSummary{text, facts} | None`, `entries:
  list[ResultEntry{entry, bullets: list[ResultBullet{text, facts}]}]`, `skills`, `coverage:
  list[CoverageRow{requirement, facts, status}]`). Stored form: `ResumeContent{summary:
  ContentSummary | None, entries: list[ContentEntry{entry_id, bullets:
  list[ContentBullet{text, statement_ids, origin: Literal["claude", "user"]}]}], skills,
  coverage}`.
- `id_map` stays out of the prompt text and is removed by `render_resume_prompt`. The task
  file keeps it.
- `RESUME_TASK_SCHEMA_FILE = "schemas/resume_task.v1.schema.json"` and
  `RESUME_RESULT_SCHEMA_FILE` are installed with the exchange files.
- `writer.build_resume_task(session, resume: Resume) -> ResumeTask`,
  `writer.render_resume_prompt(task, mode) -> str`,
  `writer.create_writer_run(session, paths, resume, mode) -> ResearchRun` (refuses while a
  writer run for the résumé is pending or exported; stores `resume.writer_task_id`; the task
  records `content_version`),
  `writer.resume_task(run) -> ResumeTask`.
- `claude_runner`: `TOOLLESS_AGENTS = {EMAIL_WRITER, RESUME_WRITER, RESUME_REVIEWER}`;
  `build_command` uses `--tools ""` and `min(max_turns, DRAFT_MAX_TURNS)` for them;
  `structured_output_schema` maps `RESUME_WRITER → ResumeResult`.
- `run_prompts.prompt_for_run` dispatches `RESUME_WRITER`.

- [ ] **Step 1: Write the failing tests**

```python
def test_task_has_no_personal_details(onboarded, resume_ready):
    # serialized prompt contains no display name, email, country, CV text or id_map
def test_task_ids_are_local_and_mapped(...): ...  # "F1" maps to a FactStatement id
def test_writer_runs_without_tools():  # build_command(..., RESUME_WRITER): "--tools" "" and "--max-turns" "3"
def test_second_writer_run_is_refused(...): ...  # Review focus 5 (pending part)
def test_schema_files_are_installed(app_paths): ...
```

  `resume_ready` is a new fixture in `tests/conftest.py`: an onboarded profile with
  fictional approved facts, a job prospect and a résumé row in `draft`.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume writer task`.

### Task 16: Result checks

**Files:** Create `.../services/resume/checks.py`. Test `backend/tests/test_resume_checks.py`.

**Interfaces:**
- `numbers_in(text: str) -> set[str]`. Normalized: thousands separators (space, U+00A0,
  U+202F, and `.` or `,` followed by exactly three digits) removed; decimal `,` becomes `.`;
  `%` attached; `k`, `M` and `+` kept as suffixes.
- `check_result(result: ResumeResult, task: ResumeTask, approved_skills: set[str]) ->
  list[str]`: one plain reason per broken rule from spec §3.5. An empty list means it passed.
  Numbers allowed in a bullet = numbers in its cited facts' text plus their entries' `dates`.
- `to_content(result, task) -> ResumeContent`: maps local ids to database ids, origin
  `claude`.
- `edit_flags(content: ResumeContent, statements: dict[int, FactStatement]) -> list[dict]`:
  for user bullets, numbers and technologies not found in their facts.

- [ ] **Step 1: Write the failing tests:** one test per rejection rule in spec §3.5 (schema,
  task id, unknown fact, uncited bullet, fact of another entry, number, technology, skill,
  email, URL, phone, placeholder, backslash, each limit); a valid result in en, fr and de
  passes; plus:

```python
def test_french_and_german_number_formats_match():  # Review focus 1
    assert numbers_in("réduit de 3,5 s sur 1 000 requêtes (40 %)") == numbers_in("cut 3.5 s over 1000 requests (40%)")
    assert numbers_in("1.000 Anfragen") == {"1000"}
def test_years_from_entry_dates_are_allowed(): ...
```

- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume result checks`.

### Task 17: Résumé lifecycle and result import

**Files:**
- Create: `.../services/resume/resumes.py`
- Modify: `services/research_import.py` (`import_run_result` dispatch)
- Test: `backend/tests/test_resumes.py`

**Interfaces:**
- `ResumeError(ValueError)`, `ResumeNotFoundError(ResumeError)`.
- `start_resume(session, http, robots, prospect_id: int, *, now) -> Resume`: job or research
  prospects only; re-check (Task 12), requirements and language (Task 13), selection
  (Task 14); `version` = previous maximum + 1; status `draft`.
- `update_resume(session, resume, data: ResumeUpdate) -> Resume`. `ResumeUpdate{language?,
  selection?: {entry_ids, statement_ids}, content?: ResumeContent, confirm_open?: bool}`.
  Selection ids must be approved facts. Content edits set origin `user` on changed bullets,
  recompute `flags`, clear `review`, and move `approved`/`prepared` back to `draft`.
- `import_writer_result(session, run, data) -> tuple[int, str]`: validates and checks
  (Task 16). A run whose `task_id` is not `resume.writer_task_id`, or whose task
  `content_version` differs from the résumé's, is stored as a failed run with "The résumé
  changed after this run started.", and the content stays untouched.
- `approve_resume(session, resume) -> Resume`: needs content; a `stored` snapshot needs
  `confirmed_open_at`; refuses while a review has `unsupported` verdicts (Task 20).
- `build_resume(session, paths, prefs, resume) -> Resume`: template check, render
  (Task 9), compile (Task 10); `prepared` when `ok` and `pages <= page_limit`, or when no
  engine was found (`.tex` export). Otherwise stays `approved`, with the message in `flags`.
- `discard_resume(session, resume) -> Resume`.
- `import_run_result` routes `RESUME_WRITER` to `import_writer_result`, wrapping
  `ResumeError` in `ResultFileError`, as for drafts.

- [ ] **Step 1: Write the failing tests:** start → paste a valid result (manual mode) →
  edit → approve → build with a fake runner → `prepared`; a deadline refusal; a client
  prospect is refused; a stale result does not overwrite edits (Review focus 5); approve
  without confirmation of a `stored` snapshot is refused; versions increase.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume lifecycle`.

### Task 18: Résumé API

**Files:** Modify `backend/src/prospectai/api/resumes.py`, `schemas/resume.py`,
`schemas/research_api.py` (`RunOut.resume_id`), `api/research.py`. Test `backend/tests/test_resume_api.py`.

**Interfaces:**
- Endpoints from spec §5 (résumés). `POST /api/resumes/{id}/write` and `/review` take
  `{mode}` and return `{run_id}`. Downloads: `resume.tex` (`text/x-tex`), `resume.pdf`
  (`application/pdf`), `resume.zip` (`application/zip`), all with
  `Content-Disposition: attachment`, `Cache-Control: no-store`, and the request header
  required.
- `ResumeOut`: id, prospect_id, title, organization, version, language, status, snapshot
  (method, fetched_at, needs_confirmation), requirements, selection, content, flags, review,
  writer_run_id, reviewer_run_id, pdf_pages, prepared_at, is_demo.
- Errors: `ResumeNotFoundError` → 404, `PostingError` and `ResumeError` → 409,
  `TemplateError` → 422.

- [ ] **Step 1: Write the failing tests:** full flow through the API; download headers;
  `RunOut.resume_id` set for writer runs; 403 without the header.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume API`.

### Task 19: Résumé pages

**Files:**
- Create: `frontend/src/pages/Resumes.tsx` (`ResumesPage`, `ResumePage`)
- Modify: `frontend/src/lib/api.ts`, `frontend/src/App.tsx` (NAV "Résumés", routes
  `/resumes` and `/resumes/:id`), `frontend/src/pages/ProspectDetail.tsx` ("Tailor résumé"
  card for job and research prospects), `frontend/src/pages/ResearchRunPage.tsx` (writer
  runs link to the résumé)
- Test: `frontend/src/test/Phase6.test.tsx`

**Interfaces:** `api.startResume(prospectId)`, `resumes(query)`, `resume(id)`,
`updateResume(id, data)`, `writeResume(id, mode)`, `reviewResume(id, mode)`,
`approveResume(id)`, `buildResume(id)`, `discardResume(id)`, and downloads through
`download()`. The editor shows requirements with coverage on the left and sections on the
right. Before the first writer run, a selection panel lists the approved facts with the
pre-selected ones ticked, and the user can change them. Each bullet shows its facts, flags
and review verdict, and has Edit / Remove / Up / Down buttons. A flag offers "Add as a fact"
(`api.addStatement` on the bullet's entry, approved). "Add from facts" adds a bullet.
Language picker, confirm-open checkbox, Approve and Build.

- [ ] **Step 1: Write the failing tests:** start from a prospect; unticking a fact updates
  the selection; editing a bullet shows a flag and "Add as a fact" creates it; approve then
  build shows the page count and downloads; an unsupported verdict blocks Approve.
- [ ] **Step 2–4:** Run, implement, run (`npm test`, `npm run build`). Expected: FAIL, then
  PASS.
- [ ] **Step 5: Commit** `Add resume pages`.

## Step 6.4: review, tracking and docs

### Task 20: Review run

**Files:**
- Create: `.../services/resume/review.py`, `backend/src/prospectai/agents/resume_reviewer.md`
- Modify: `schemas/resume.py` (`ReviewTask`, `ReviewResult`), `run_prompts.py`,
  `claude_runner.py` (schema map), `research_import.py`, `exchange_files.py`
- Test: `backend/tests/test_resume_review.py`

**Interfaces:**
- `ReviewTask` (format `prospectai.resume_review_task.v1`, bullets `B1…` with their facts'
  text only, `id_map`). `ReviewResult` (format `prospectai.resume_review_result.v1`,
  `verdicts: list[{bullet, verdict: Literal["supported", "overstated", "unsupported"],
  reason ≤ 300}]`, one per bullet, no others).
- `create_review_run(session, paths, resume, mode) -> ResearchRun` (needs content; one
  pending at a time; the task records `content_version`);
  `import_review_result(session, run, data) -> tuple[int, str]` (stores `resume.review`
  keyed by content bullet index; refused as in Task 17 when `content_version` changed);
  `blocks_approval(resume) -> bool`.

- [ ] **Step 1: Write the failing tests:** the task holds only bullets and facts; a verdict
  for every bullet is required; `unsupported` blocks approval; an edit clears the review;
  runs without tools.
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume review`.

### Task 21: Tracking and demo data

**Files:** Modify `services/resume/resumes.py` (activity on prepared), `services/tracking.py`
(`ACTIVITY_LABELS["resume_prepared"] = "Résumé prepared"`; `log_activity(...,
resume_id: int | None = None)`), `schemas/tracking.py` (`ActivityIn.resume_id`),
`services/demo.py`, `frontend/src/components/outreach.tsx` (TrackingForm résumé picker for
"Application sent"). Test `backend/tests/test_tracking.py`, `backend/tests/test_resumes.py`.

**Interfaces:** Preparing a résumé logs `RESUME_PREPARED` with "Version N, LANGUAGE". An
`application_submitted` activity may carry `resume_id`, which must belong to the same
prospect. The demo loads a fictional template (with markers and the starter snippet), facts
for "Alex Example" and one draft résumé. `remove_demo` removes demo facts, résumés,
snapshots and their output folders.

- [ ] **Step 1: Write the failing tests:** activity on prepare; résumé of another prospect
  refused; demo load and removal leave nothing behind (database rows and
  `resume_output_dir`).
- [ ] **Step 2–4:** Run, implement, run. Expected: FAIL, then PASS.
- [ ] **Step 5: Commit** `Add resume tracking`.

### Task 22: Docs and final checks

**Files:** Create `docs/RESUME.md`. Modify `docs/PRIVACY.md`, `docs/ARCHITECTURE.md`,
`docs/DATABASE.md` (tables and migration), `docs/SOURCES.md` (GitHub: what it receives,
the allowance), `docs/ROADMAP.md` (Phase 6 tailored résumés; production readiness becomes
Phase 7, benchmark and release Phase 8), `docs/PROGRESS.md` (Phase 6 table citing the tests
above), `README.md` (status line and a "Tailored résumés" section, no diagrams).

- [ ] **Step 1:** Write the docs. `RESUME.md` covers facts and imports, the markers, the seven
  commands with the starter snippet, section titles, engines (MiKTeX and TeX Live) and the
  build safety flags, what a writer or reviewer task contains, and what is never done.
- [ ] **Step 2: Run** from `backend/`: `ruff check . && ruff format --check . && pytest -q`.
  Expected: all pass.
- [ ] **Step 3: Run** from `frontend/`: `npm test && npm run build`. Expected: all pass.
- [ ] **Step 4: Run** `python scripts/privacy_audit.py`. Expected: "Privacy audit passed".
- [ ] **Step 5:** Manual run with the demo data and a scratch data folder: import facts,
  upload the demo template, start a résumé, paste a result, approve, build (with MiKTeX if
  installed), log "Application sent".
- [ ] **Step 6: Commit** `Update docs for phase 6`.
