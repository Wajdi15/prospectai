# Progress checklist

A box is ticked only when its acceptance criterion has been checked by a test or
a command, and the evidence is listed. Phases 2–7 are described in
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
