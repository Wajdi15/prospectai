# Progress checklist

A box is ticked only when its acceptance criterion has been checked by a test or
a command, and the evidence is listed. Phases 3–7 are described in
[ROADMAP.md](ROADMAP.md).

## Phase 1: Foundation (complete, 2026-12-15)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 1.1 | Initialize project | Repo has a backend package, frontend app, MIT LICENSE and the required docs. | `git ls-files` | [x] |
| 1.2 | Git security | `.gitignore` exists before any private file. Gitleaks config and pre-commit hooks are present. `scripts/privacy_audit.py` passes on tracked files and catches a planted leak. | `python scripts/privacy_audit.py` | [x] |
| 1.3 | App-data directories | Data and exchange roots resolve with platformdirs, are created on init, and are refused when they are inside the repo or inside each other. | `tests/test_paths.py`; `prospectai init` with a data dir inside the repo exits with code 2 | [x] |
| 1.4 | Database models | 13 tables with FKs, indexes, unique and check constraints, and timestamps. | `tests/test_models.py` | [x] |
| 1.5 | Migrations | `alembic upgrade head` builds the schema. Autogenerate finds no difference from the models. Downgrade to base works. | `tests/test_migrations.py` | [x] |
| 1.6 | Minimal backend | `/api/health` works. Server refuses non-loopback hosts. The request guard blocks bad Host, bad Origin, cross-site requests and missing headers. | `tests/test_security.py`, `tests/test_paths.py` | [x] |
| 1.7 | CV upload | PDF/TXT only, magic bytes checked, size and page limits enforced, random storage name, stored outside the repo. | `tests/test_cv_upload.py` | [x] |
| 1.8 | Skill and qualification review | Suggestions come with their source line. Location and work authorization are never extracted. Only approved items are saved. | `tests/test_cv_extraction.py`, `tests/test_profile_api.py` | [x] |
| 1.9 | Onboarding and profile | The 10 onboarding steps persist. Country codes are validated. Work authorization defaults to `unknown`. Daily targets default to 15/10/5 and are validated. | `tests/test_profile_api.py`, `src/test/Onboarding.test.tsx`, manual browser run | [x] |
| 1.10 | Secrets | Provider keys go to the keyring only. The API never returns them. All providers are disabled by default. | `tests/test_secrets.py` | [x] |
| 1.11 | Log redaction | Emails, phone numbers and keys are masked in log output. | `tests/test_logging.py` | [x] |
| 1.12 | Frontend | Onboarding wizard, profile, settings and dashboard render. Unit tests pass. Production build succeeds. | `npm test` (8 tests), `npm run build` | [x] |
| 1.13 | Private files outside Git | After a fictional onboarding run, every created file is under the data root and `git status` shows nothing new. | `tests/test_private_files.py`; manual browser run | [x] |
| 1.14 | Docs and scripts | README, CLAUDE.md, SECURITY, CONTRIBUTING and docs/*. Setup and start scripts for Windows and Unix exist. | Files present; `scripts/setup.ps1` run on Windows 11 | [x] |

### Not verified in Phase 1

* `scripts/setup.sh` and `start.sh` have not been run on macOS or Linux yet. CI covers the
  backend on all three OSes, and full install tests are Phase 6.
* gitleaks was not run locally (not installed on the development machine). It runs in CI
  and in pre-commit.
* Keyring storage was tested with an in-memory store, not the real OS keychain.

## Phase 2: Research engine (complete, 2026-12-15)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 2.1 | Research task and result schemas | Versioned formats (`research_task.v1`, `research_result.v1`) with published JSON Schemas. Items need at least one evidence entry. Non-public or non-http URLs, `verified_email` claims, personal mailboxes, emails or phones without a supporting excerpt, phone numbers of people, contacts whose excerpt does not name them and future retrieval dates are rejected. | `tests/test_research_schemas.py`, `tests/test_exchange_files.py` | [x] |
| 2.2 | Normalization | URLs lose tracking parameters, fragments, `www.` and default ports; job-board ids are kept. Names ignore case, accents, punctuation and legal suffixes. | `tests/test_normalize.py` | [x] |
| 2.3 | Task generation (Cowork, Claude Code, manual) | Tasks contain only the profile fields their agent needs, never name, contact details, current country, work authorization or CV text. Files are written only to `<exchange>/tasks`, never overwritten. The prompt is self-contained. | `tests/test_research_tasks.py` | [x] |
| 2.4 | Agent instructions | Job Hunter, Client Hunter, Research Hunter, Company Researcher, Prospect Reviewer and Email Writer. Claude Code subagents (explicit tool lists) and a skill, plus separate Cowork instructions, are written to the exchange folder. | `tests/test_exchange_files.py` | [x] |
| 2.5 | Transactional JSON import | File-level errors import nothing and keep the run open. Invalid items are rejected with a reason; valid ones are kept. An unexpected error rolls back the whole file. A chat reply with a code block is accepted. | `tests/test_research_import.py` | [x] |
| 2.6 | Source evidence and deduplication | Every imported opportunity, organization, contact and contact channel has evidence with a source URL. Re-importing the same posting, under another URL format or another URL with the same fingerprint, creates no new records and counts a duplicate. A channel recorded for another owner is not re-linked. | `tests/test_research_import.py` | [x] |
| 2.7 | Results folder import and watcher | Valid files are imported and moved to `archive/imported`; broken or unknown files to `archive/failed`. The watcher is off by default and waits until a file stops changing. | `tests/test_results_folder.py` | [x] |
| 2.8 | Claude Code runner | WebSearch and WebFetch only, `dontAsk`, turn limit, timeout, one run at a time, daily cap, empty temporary folder, prompt on stdin, billing variables removed, refuses non-subscription logins, never runs a `.cmd` wrapper. | `tests/test_claude_runner.py` (fake process); real run, see below | [x] |
| 2.9 | Research and prospect API | Runs, prompts, paste import, folder import, Claude Code start and cancel, settings, summary, prospect list and details with evidence. | `tests/test_research_*.py`, `tests/test_demo_and_prospects.py` | [x] |
| 2.10 | Frontend | Research, run, Prospects and Prospect detail pages; research settings; dashboard counts. External links only for http(s). | `npm test` (13 tests), `npm run build`, manual browser run | [x] |
| 2.11 | Synthetic demo | One run per hunter with fictional data on reserved domains, including items that are rejected or deduplicated on purpose. Everything is labeled demo and removable. Nothing is written inside the repository. | `tests/test_demo_and_prospects.py`, `tests/test_private_files.py`, manual browser run | [x] |

### Real Claude Code run (2026-12-15)

Claude Code 2.1.287, Team plan, signed in with claude.ai, fictional profile, scratch data
folders, one job requested. All flags above were accepted, including `--restricted`,
`--json-schema` and `--max-turns`. The run took 11 turns and about 100 seconds and returned
one job opening with two evidence pages, an application URL and one published contact;
it passed validation and was imported. A first attempt with a 20-turn limit ended with exit
code 1 and no message: the CLI reports such errors as JSON on standard output, which the
runner now reads and shows (`test_cli_error_reported_on_stdout_is_shown`).

### Not verified in Phase 2

* Cowork was not run end to end: it has no API and needs the desktop app. The folder
  import it relies on is tested with files written the same way.
* Pasting a prompt into a real Claude chat was not tested; the paste import of a chat-style
  reply is.
