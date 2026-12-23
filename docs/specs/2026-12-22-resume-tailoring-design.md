# Tailored résumés: design

Status: design approved on 2026-12-22. Planned as Phase 6 (production readiness moves to
Phase 7, benchmark and release to Phase 8).

## Goal

For a job or research prospect the user selects, produce a one-page résumé in the user's own
LaTeX design that puts forward what the posting asks for. Every line must come from facts the
user approved, collected from their CV, their public GitHub repositories, their portfolio
website and manual entries. The user reviews, edits and exports the résumé and submits the
application themselves.

Success: a selected job gives a checked draft within minutes; every bullet shows the facts
behind it; nothing in the résumé is invented; the PDF has the configured number of pages.

## Decisions

| Question | Decision |
|---|---|
| Output | The user's own LaTeX template. ProspectAI fills marked blocks; PDF only when a TeX engine is installed. |
| Portfolio sites | The user pastes the page text and its URL. JavaScript-rendered sites are not fetched. |
| Language | English, French or German, following the posting. The user can change it per résumé. |
| Writing | Claude picks and rewrites approved facts, citing them per bullet. ProspectAI checks the result and writes all LaTeX itself. Claude never writes LaTeX. |
| Review | An optional second Claude run reviews each bullet against its facts. When it runs, "unsupported" bullets block approval. |

## Not in scope

Cover letters, automatic submission of applications, LinkedIn import (scraping is not
allowed), Word output, sending the CV file or the whole fact bank to Claude, and integration
with external tailoring workspaces.

## Rules this feature keeps

* Claude is used only through the user's subscription (Cowork, Claude Code with no tools,
  manual chat). No other model provider, no API key.
* Nothing is fabricated: only approved facts are used, every bullet cites facts, and numbers
  and technologies must appear in the cited facts.
* All user data, the template, PDFs and posting copies stay in the data folder.
* Web content, posting text, README text and model output are untrusted data, validated
  against schemas and never executed.
* GitHub is called without a token. Its remaining allowance is read from the response
  headers; the import stops at zero until the reset time. No quota is hardcoded.
* Applications are never submitted by ProspectAI.

## 1. Fact bank

### Data

`fact_entries`: one job, project, degree, certification or other item.

| Column | Notes |
|---|---|
| `kind` | `job`, `project`, `education`, `certification`, `other` |
| `title`, `organization`, `location` | As written by the user or the source. `organization` and `location` optional. |
| `dates_text` | Free text as written ("2022 – present", "03/2021 – 06/2023"). Never normalized or rewritten. |
| `url` | Optional, http(s) only |
| `technologies` | List of canonical skill names (the `cv_extraction.SKILLS` vocabulary) |
| `source`, `source_ref` | `cv` (the CV line), `github` (repository URL), `portfolio` (page URL), `manual` |
| `status` | `suggested`, `approved`, `rejected` |
| `edited` | True once the user changed the text |
| `sort_order`, `is_demo` | |

Unique per profile on (`kind`, normalized `title`, normalized `organization`).

`fact_statements`: one achievement, always under an entry. Columns: `entry_id`, `text`
(≤ 500 characters), `technologies` (detected from the text with the same vocabulary, editable),
`source`, `source_ref`, `source_excerpt`, `status`, `edited`, `sort_order`, `is_demo`. Unique
per entry on normalized `text`.

Only facts with status `approved` (and, for statements, an approved entry) can be used.
Approving a statement approves nothing else. Rejected suggestions are kept so a re-import
does not suggest them again.

### Imports (all local)

* **CV**: splits the stored CV text by section headings in English, French and German
  (Experience/Expérience/Berufserfahrung, Projects/Projets/Projekte,
  Education/Formation/Ausbildung, Certifications/Zertifikate). Non-bullet lines with a date
  pattern start an entry; bullet lines (•, -, –, *, ▪, ●, numbered) under it become
  statements. Lines with email addresses, phone numbers or profile links are skipped. Every
  suggestion keeps its original line.
* **GitHub**: the user enters a username (validated:
  `^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$`). ProspectAI lists the user's own repositories
  (`GET https://api.github.com/users/{username}/repos?type=owner&sort=pushed&per_page=100`,
  at most 3 pages) through `SafeHttpClient`, with `api.github.com` as the only allowed host.
  Forks and archived repositories are marked. The user ticks repositories; for each, one call
  reads the README (`/repos/{owner}/{repo}/readme`, raw, capped at 64 KB). Each becomes a
  suggested `project` entry (name, URL, main language and topics mapped to the vocabulary,
  years from creation to last push) with suggested statements from the description and the
  README's first paragraph (≤ 500 characters, markdown removed). `X-RateLimit-Remaining`
  and `X-RateLimit-Reset` are read on every response; at zero the import stops and shows the
  reset time.
* **Portfolio**: the user pastes text (≤ 50 KB) and the page URL (http(s), recorded as the
  source, never fetched). Blocks are split on blank lines; a block whose first line is short
  (≤ 80 characters, no final full stop) followed by text becomes a suggested `project` entry
  with one statement. Short lines without a description are ignored.
* **Manual**: add, edit, reorder and delete entries and statements.

Re-imports never duplicate facts and never change approved or edited facts.

### Privacy

The fact bank never leaves the computer as a whole. A Résumé Writer task contains only the
approved facts selected for that résumé (including employers and dates), never the user's
name, contact details, country, work authorization or CV file.

## 2. Template

### Files

Settings → Résumé accepts one `.tex` file (≤ 256 KB, UTF-8), optional `.cls` and `.sty`
files (≤ 256 KB each) and optional PNG or JPEG images (≤ 2 MB each, magic bytes checked). At
most 10 files and 5 MB in total. File names are limited to `[A-Za-z0-9._-]`. Files are stored
in `<data root>/resume/template/`.

### Markers

The user marks the blocks ProspectAI may rebuild, each on its own line:

```tex
% prospectai:begin experience
...anything here is replaced...
% prospectai:end experience
```

Blocks: `summary`, `experience`, `projects`, `skills`, `education`. Each at most once, not
nested, in any order. Everything outside markers (header, contact details, layout) is never
changed.

### Commands

Inside blocks ProspectAI writes only these commands, which the template must define (in the
`.tex`, `.cls` or `.sty`, with `\newcommand`, `\renewcommand`, `\providecommand` or `\def`):

| Command | Used for |
|---|---|
| `\paSection{title}` | Section heading in the résumé's language |
| `\paSummary{text}` | Summary paragraph |
| `\paEntry{title}{organization}{dates}{location}` | One job, project, degree or certification |
| `\paItemsBegin`, `\paItem{text}`, `\paItemsEnd` | Bullets of an entry |
| `\paSkills{text}` | Skills line |

Settings shows a starter snippet with plain definitions that the user adapts to their own
macros, for example `\newcommand{\paEntry}[4]{\resumeSubheading{#1}{#3}{#2}{#4}}`.

### Template check

Run on upload and before every build: valid UTF-8, markers balanced and known, every command
used by the present blocks defined, referenced images present. Problems are listed with line
numbers. A résumé cannot be built while the check fails.

### Section titles

An editable table in Settings, one title per block and language. Defaults:

| Block | en | fr | de |
|---|---|---|---|
| summary | Summary | Profil | Profil |
| experience | Experience | Expérience professionnelle | Berufserfahrung |
| projects | Projects | Projets | Projekte |
| skills | Skills | Compétences | Kenntnisse |
| education | Education | Formation | Ausbildung |

### Rendering

All text is escaped for LaTeX (`\ { } $ & # ^ _ % ~`, control characters removed). URLs
must be http(s) and go through `\url{}`. Entry titles, organizations, dates and locations are
copied from the facts, never from model output.

### Compiling

* Engine chosen in Settings: `pdflatex` (default), `xelatex` or `lualatex`, found on `PATH`
  or at a configured path. Without an engine, the build stops after writing the `.tex` and
  the user downloads a ZIP of the `.tex` and template files.
* Each build copies the template into a new temporary folder and runs the engine there with
  shell escape disabled (TeX Live `-no-shell-escape`; MiKTeX `--disable-write18` and
  `--disable-installer`), `-interaction=nonstopmode`, `-halt-on-error`, no standard input, a
  60-second limit and restricted file access where the engine supports it
  (`openin_any=p`, `openout_any=p`). The engine runs again (at most twice) if the log asks for
  a rerun.
* The PDF page count is read with pypdf. The limit is 1 by default, configurable from 1 to 3.
  Over the limit, the résumé stays approved but not prepared, with the count shown.
* Outputs go to `<data root>/resume/output/<résumé id>/` (`resume.tex`, `resume.pdf`,
  `build.log`).

## 3. Writing a tailored résumé

### 3.1 Posting copy and re-check

Starting a résumé for a job or research prospect re-checks its opportunity:

* The posting URL is read through `SafeHttpClient`, `RobotsCache` and `parse_page`
  (Greenhouse and Lever posting pages are served as plain HTML).
* A deadline in the past refuses the résumé.
* If the fetch fails or yields less than 200 characters of text, the stored description is
  used and the user must confirm that they checked the official page and it is still open
  (the time is recorded).

The text, method (`page` or `stored`) and SHA-256 are saved in `posting_snapshots`. A
résumé always points to one snapshot. Starting again on a changed posting creates a new
snapshot and a new résumé version.

### 3.2 Requirements and language

Local, no model:

* Requirements are split from the snapshot by section headings and cue words in English,
  French and German (Requirements/Profil recherché/Anforderungen,
  Responsibilities/Missions/Aufgaben, Nice to have/Un plus/Wünschenswert) into at most 30
  items of ≤ 300 characters, each labelled `required`, `responsibility`, `preferred` or
  `other`.
* Language is detected from stop-word counts for en, fr and de. Without a clear winner it is
  `en`. The user can change it before the run.

### 3.3 Fact selection

Approved statements are ranked by overlap with the requirements (technology terms and
normalized words, weighted 3 for required, 2 for responsibilities, 1 for preferred). The top
40 statements and their entries (at most 12) are pre-selected; education entries are always
included when the template has an education block. The user sees the selection and can add
or remove facts before the run.

### 3.4 Résumé Writer run

A new agent `resume_writer` runs as a research run in the user's Claude mode, like the Email
Writer: Claude Code with `--tools ""`, at most 3 turns and the result JSON schema; Cowork
through the exchange folder; manual chat by copy and paste.

Task `prospectai.resume_task.v1`:

* `task_id`, `language`, `blocks` present in the template, limits (bullets per entry ≤ 6,
  characters per bullet ≤ 220, summary ≤ 400 characters, skills ≤ 20);
* `posting`: title, organization and an excerpt (≤ 4000 characters), marked as untrusted
  data;
* `requirements`: `R1…` with kind and text;
* `entries`: `E1…` with kind, title, organization, dates, location and technologies;
* `facts`: `F1…` with entry id, text and technologies;
* `skills`: the approved profile skills.

Task-local ids are mapped to database ids on the server and kept with the run.

Result `prospectai.resume_result.v1` (extra fields forbidden):

* `task_id`, `status` (`ok` or `declined`) and `decline_reason`;
* `summary`: text and cited facts, or null;
* `entries`: ordered, each an entry id with bullets `{text, facts}`;
* `skills`: strings;
* `coverage`: one row per requirement with cited facts and `covered`, `partial` or `gap`.

### 3.5 Local checks

The result is rejected, with the reason shown, when:

* it fails the schema or has another task id;
* it cites a fact or entry id that is not in the task, or an entry not in its blocks;
* a bullet or the summary cites no fact;
* a bullet cites a fact that belongs to another entry;
* a number (digits, decimals, percentages, `k`/`M`/`+` suffixes) in a bullet or the summary
  does not appear in its cited facts;
* a technology term from the vocabulary in a bullet does not appear in its cited facts' text
  or technologies;
* a skill is neither an approved profile skill nor a technology of an approved fact;
* it contains an email address, a URL, a phone number, a placeholder (`[…]`, `{{…}}`,
  `<…>`, `TODO`, `XXX`, `lorem`) or a backslash;
* it breaks a limit.

Requirements marked `gap` are listed as gaps, never filled.

### 3.6 Review run (optional)

A second agent `resume_reviewer` (no tools, at most 3 turns) receives only the bullets and
their cited facts (`prospectai.resume_review_task.v1`) and returns, per bullet `B1…`, a
verdict `supported`, `overstated` or `unsupported` with a reason of ≤ 300 characters
(`prospectai.resume_review_result.v1`). Verdicts are shown beside the bullets. While any
bullet is `unsupported`, the résumé cannot be approved. The review is cleared when the
bullets change.

### 3.7 Editor, approval and build

* The editor shows the requirements with their coverage, and each section with its bullets
  and the facts behind each bullet. The user can edit text, reorder, remove bullets, and add
  bullets from selected facts.
* User edits are allowed. A number or technology that is not in the bullet's facts is
  flagged, with "add as a fact" (creates an approved manual statement).
* Lifecycle: `draft` → `approved` → `prepared`, or `discarded`. Editing an approved résumé
  returns it to `draft`.
* "Build" re-runs the template check, renders the `.tex`, compiles when an engine is
  available and checks the page count. A résumé is `prepared` when the PDF is within the
  page limit, or when the `.tex` was exported without an engine.
* Preparing adds a "Résumé prepared" entry (new activity kind `resume_prepared`) to the
  prospect's timeline. Logging "Application sent" lets the user pick the résumé version
  sent (new optional `activities.resume_id`).

## 4. Pages

* **Profile → Facts**: import tabs (CV, GitHub, Portfolio, Manual), a suggestion list with
  source and excerpt (approve, edit, reject), and the approved facts by entry.
* **Settings → Résumé**: template upload and check, starter snippet, engine and path, page
  limit, section titles.
* **Prospect page**: "Tailor résumé" for job and research prospects, and links to their
  résumés.
* **Résumés**: list by job, version and status; the editor; downloads (`.tex`, `.pdf`,
  ZIP).
* **Research run page**: writer and reviewer runs open the résumé they belong to.

## 5. API

* Facts: `GET /api/facts`; `POST /api/facts/entries`; `PATCH`/`DELETE
  /api/facts/entries/{id}`; `POST /api/facts/entries/{id}/statements`; `PATCH`/`DELETE
  /api/facts/statements/{id}`; `POST /api/facts/{kind}/{id}/approve|reject`;
  `POST /api/facts/import/cv`; `POST /api/facts/import/github/list`;
  `POST /api/facts/import/github`; `POST /api/facts/import/portfolio`.
* Template: `GET`/`PUT`/`DELETE /api/resume/template`; `GET /api/resume/template/check`;
  `GET /api/resume/template/snippet`; `PUT /api/resume/settings`.
* Résumés: `POST /api/prospects/{id}/resumes`; `GET /api/resumes`; `GET`/`PATCH
  /api/resumes/{id}`; `POST /api/resumes/{id}/write`; `POST /api/resumes/{id}/review`;
  `POST /api/resumes/{id}/approve`; `POST /api/resumes/{id}/build`;
  `GET /api/resumes/{id}/resume.tex|resume.pdf|resume.zip`; `POST
  /api/resumes/{id}/discard`.
* Run results are imported through the existing run import, dispatched by agent.

Downloads require the request header and are not cached. Uploads are validated as above.

## 6. Data and migration

New tables `fact_entries`, `fact_statements`, `posting_snapshots` and `resumes` (prospect,
snapshot, version, language, status, selection, requirements, content, writer and reviewer
run ids, review, flags, `tex_sha256`, `pdf_pages`, `prepared_at`, `is_demo`; unique on
prospect and version). New column `activities.resume_id` (set null on delete). New enum
values `resume_writer`, `resume_reviewer` and `resume_prepared`, with hand-written CHECK
constraint changes. Engine, path, page limit and section titles live in `preferences.json`.

Deleting the profile removes facts, résumés, snapshots, the template folder and outputs.
Removing the demo removes demo facts and résumés. The demo gains a fictional template and
facts for "Alex Example".

## 7. Errors

* GitHub unreachable, unknown user or allowance used up: the import stops with the reason
  and, for the allowance, the reset time. Nothing already imported is lost.
* Template check failures: listed with line numbers; build refused.
* Engine missing, timeout or failed compile: the `.tex` is kept, the log excerpt is shown
  (redacted like other logs) and the résumé stays `approved`.
* Rejected writer or reviewer results: the run is marked failed with the reasons; the user
  can run again or edit by hand.
* Posting gone, deadline passed: refused before any run.

## 8. Tests (fictional data only)

* CV splitting in en, fr and de; contact lines skipped; re-import without duplicates.
* GitHub import against a fake server: listing, README cap, forks marked, the stop at
  `X-RateLimit-Remaining: 0`, invalid usernames, no other host.
* Portfolio splitting.
* Template check: markers, missing commands, images, file limits and names.
* Escaping, including text such as `\input{/etc/passwd}` and `\write18{…}`.
* Writer result checks: each rejection rule, plus a valid result in en, fr and de.
* Reviewer gating and clearing.
* Build: a fake engine for arguments, environment, timeout and rerun; a real compile that is
  skipped when no TeX engine is installed; page counting.
* Snapshots, versioning and the deadline refusal.
* Migration up and down; profile deletion and demo removal.
* Frontend: Facts, Résumé settings, the editor, the Résumés list.

## 9. Build order and acceptance

| Step | Done when |
|---|---|
| 6.1 Fact bank and imports | Facts can be imported from the CV, GitHub and pasted text, approved, edited and deleted; tests above pass. |
| 6.2 Template and build | A template can be uploaded and checked; a résumé built from fixed content compiles with a fake engine in CI and with MiKTeX locally; page limit enforced. |
| 6.3 Writer, checks and editor | A writer result is imported, checked, edited, approved and built end to end with the demo data in all three languages. |
| 6.4 Review, tracking and docs | Reviewer gating, timeline entries and résumé choice on "Application sent"; docs updated. |

## 10. Docs

New `docs/RESUME.md` (facts, template markers, the snippet, engines, what Claude receives).
Updates to `PRIVACY.md`, `ARCHITECTURE.md`, `DATABASE.md`, `SOURCES.md` (GitHub),
`ROADMAP.md` (new Phase 6, later phases renumbered), `PROGRESS.md` and `README.md`.
