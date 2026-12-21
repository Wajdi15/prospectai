# Progress checklist

A box is ticked only when its acceptance criterion has been checked by a test or
a command, and the evidence is listed. Phases 6 and 7 are described in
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

## Phase 3: Contact intelligence (complete, 2026-12-16)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 3.1 | SSRF-safe HTTP client | Private, loopback, link-local, multicast, IPv4-mapped and 6to4 addresses are refused at connect time, also when DNS returns a mix. Redirects to internal addresses are blocked. Credentials are dropped on cross-host redirects. Size cap, no cookies, per-host rate limit, identifying User-Agent. One retry for GET on connection reset, none for POST. | `tests/test_http_client.py` | [x] |
| 3.2 | robots.txt | RFC 9309 longest match, Allow wins ties, `*` and `$`, product-token group, `/robots.txt` always allowed. 4xx allows all; 5xx or unreachable disallows all and says why. Cached. | `tests/test_http_client.py`, `tests/test_websites.py` | [x] |
| 3.3 | Official website extraction | Contact and careers pages first, at most 6 pages, robots.txt at every hop, no redirects to other sites, no social networks or aggregators, no PDFs. Same-domain addresses only, no webmail, no mobile numbers, scripts never read. Role addresses become organizational, named ones professional. Every channel has evidence with an excerpt and a content hash. A second scan creates nothing. | `tests/test_websites.py`; live run below | [x] |
| 3.4 | Greenhouse and Lever | Jobs filtered by target countries (or remote) and keywords, HTML converted to text, posting page as evidence and application URL, Lever EU fallback, board names validated, re-import counts duplicates, adapter runs cannot be sent to Claude. | `tests/test_job_boards_and_cordis.py`; live run below | [x] |
| 3.5 | CORDIS | Never downloads; reads a zip the user put in `<data root>/imports/` into a local index. Only ongoing projects with a coordinator in the target countries. | `tests/test_job_boards_and_cordis.py`; live run below | [x] |
| 3.6 | Registers | Companies House (key as Basic user, not in the URL), Recherche d'entreprises and OpenAlex/ROR. Search stores nothing; the user picks the record. One record per organization. Only current directors' names and roles are stored. French objections and protected entries are honoured. An OpenAlex budget error blocks it locally until the next day. | `tests/test_registries.py`; live run below | [x] |
| 3.7 | Optional providers and hard stop | Hunter and Verifalia are off by default. The free balance is read before every call and the call is refused when it does not cover it. A provider quota error blocks further calls without new requests. Verifalia uses free credits only and a 5-minute retention. Hunter uses found addresses only, confirms them on the source page when website reading is on, and stores others as unverified. Your own limit per source is enforced. | `tests/test_providers.py`, `tests/test_websites.py` | [x] |
| 3.8 | Verification statuses | `not_checked`, `deliverable`, `risky`, `undeliverable`, `unknown`. Catch-all and accept-all are never deliverable. Only a deliverable check upgrades an unverified email. Demo data and non-email channels are never sent. Migration `1d13b41fc693` upgrades and downgrades. | `tests/test_providers.py`, `tests/test_migrations.py` | [x] |
| 3.9 | Credentials and settings | Keys go to the keychain under `provider/<source>/<field>`, never to files or responses. Unknown sources and fields are refused. Prospeo cannot be turned on and says why. | `tests/test_secrets.py` | [x] |
| 3.10 | API and frontend | Sources settings (on/off, keys, own limit, usage, free allowance check), CORDIS file panel, job board and CORDIS import on the Research page, organization tools (website, contact pages, register search and link, Hunter) and per-address checks on the prospect page. | `npm test` (18 tests), `npm run build`, manual browser run | [x] |
| 3.11 | Docs | [SOURCES.md](SOURCES.md) lists each source's endpoints, limits as read on 2026-12-15, what it receives and the decisions taken. | File present | [x] |

Backend: 222 tests pass, ruff clean.

### Live run (2026-12-16)

Fictional profile, scratch data folders (deleted afterwards), real public endpoints:

* One public Greenhouse board: 5 of 236 open jobs matched and were imported.
* One public Lever site: 5 of 100 open jobs matched and were imported.
* CORDIS Horizon Europe CSV zip (downloaded in a browser): index built with 24,628
  projects and 152,738 organization rows; a keyword search imported 5 ongoing projects in
  under a second, sharing one organization record between two projects.
* OpenAlex without a key: the coordinator of one project was found and linked to its ROR
  record.
* Recherche d'entreprises: a French research institute was found and linked; the register
  lists no executives for it, so no people were added.
* Official website of one university: 12 channels (an organizational email, business phone
  numbers and a careers page) read in 8 seconds. A second scan found the same 12 and created
  nothing.

This network reset some TLS connections at random (curl and plain httpx also failed about
half the time). That led to the GET retry and to a clearer message when robots.txt cannot
be read.

### Not verified in Phase 3

* Hunter, Verifalia and Companies House were not called live: no keys were available. Their
  adapters follow the official docs read on 2026-12-15 and are tested with recorded-format
  responses only.
* OpenAlex with a free key, and Lever's EU host, were tested only with mocked responses.
* Website extraction was run live on one site. Its rules are heuristics and will miss
  addresses on sites that render contact details with JavaScript.
* The real OS keychain is still untested (in-memory store in tests).


## Phase 4: Dashboard (complete, 2026-12-16)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 4.1 | Transparent scoring | Five criteria with default weights 35/25/15/15/10. Every criterion has points and reasons, and the points add up to the total. Missing facts earn nothing and say so. Matching is literal and whole-word. Work authorization is used only as entered, and not for client work. Scored on import, on profile changes and on campaign changes. | `tests/test_scoring.py` | [x] |
| 4.2 | Campaign weights | Weights are whole numbers from 0 to 100 adding up to 100. Changing them rescores the campaign; `null` returns to the defaults. | `tests/test_scoring.py`, `tests/test_campaigns.py` | [x] |
| 4.3 | Campaign management | Create, edit, pause, archive and delete (only when empty). Names are unique regardless of case. Runs go to the chosen campaign and use its keywords, countries and daily target; paused, archived or wrong-kind campaigns are refused. Without a choice, the oldest active campaign of the kind is used, also after a rename. Statistics per campaign. | `tests/test_campaigns.py` | [x] |
| 4.4 | Prospect management | Filters by campaign, kind, status, country, source, remote policy, minimum score and published contact; sorting by date, score, deadline, posting date and organization; literal text search including notes. Status changes are recorded in the timeline; notes are saved and cleared; bulk status changes. Invalid filters are refused. | `tests/test_prospect_management.py` | [x] |
| 4.5 | Research history | Filters by campaign, status, agent and demo data, with paging and campaign names. | `tests/test_history_and_exports.py` | [x] |
| 4.6 | Evidence inspection | Every evidence row says what it supports and links to its prospect; filters by text, source type, run and prospect. | `tests/test_history_and_exports.py` | [x] |
| 4.7 | CSV and JSON export | Same filters as the list. CSV cells cannot become formulas, and the CSV contains no email addresses. JSON contains full details with evidence and scores. Downloads need the request header and are not cached. | `tests/test_history_and_exports.py` | [x] |
| 4.8 | Profile editing | Every profile field can be edited; only changed fields are sent; scored fields trigger a recalculation. | `npm test` (`Phase4.test.tsx`) | [x] |
| 4.9 | Frontend | Campaigns, Prospects, prospect detail (status, notes, score explanation, timeline), History and Evidence pages, campaign choice for research runs. | `npm test` (26 tests), `npm run build`, manual browser run with the demo data | [x] |
| 4.10 | Screenshots | Four screenshots in `docs/screenshots/`, made with the synthetic demo only, PNG files without metadata. | Files present; checked by eye | [x] |

Backend: 354 tests pass, ruff clean. Frontend: 26 tests pass, build succeeds.

### Not verified in Phase 4

* Scores were checked against the demo data and the tests. How useful they are on real
  results will only show in the Phase 7 benchmark.
* Performance with many thousands of prospects was not measured. Rescoring runs in the
  request; a large database may make profile saves slow.
* Exports were opened in a CSV reader in tests, not in Excel, LibreOffice or Numbers.

## Phase 5: Outreach (complete, 2026-12-21)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 5.1 | Channel eligibility | Only addresses published by the organization and application pages can get a draft; application pages only for applications. Phones, provider-reported addresses and undeliverable addresses never do. The result is per channel, with reasons, and separate from the score. | `tests/test_outreach.py` | [x] |
| 5.2 | Country rules | Twelve default rules with official sources, overridable per country and validated. Client messages need the recipient's and the sender's rule; the stricter wins; consent, review, a missing rule or a missing country means no draft. The UK rule needs an active Companies House company that is not a limited partnership. Required content (name, opt-out, postal address, source, ad notice) comes from the rules, and a missing name or postal address blocks the draft. | `tests/test_outreach.py` | [x] |
| 5.3 | Do-not-contact list and duplicates | Addresses, domains (with subdomains) and organizations block drafts. No second message to a channel for the same prospect; one open draft per channel; a client cooldown per organization (90 days by default, configurable). Rules, list and profile changes re-check every prospect. | `tests/test_outreach.py` | [x] |
| 5.4 | Drafts | Template drafts use only stored facts. Lifecycle: review, approve, export, mark as sent, discard; edits reset the review; the check runs again at every step. The closing block is built from the profile and rules. The `.eml` file has only `To`, `Subject` (no line breaks) and `X-Unsent`, and is not cached. Sent drafts are kept and add an activity and a status change. | `tests/test_outreach.py` | [x] |
| 5.5 | Email Writer | Draft tasks contain no addresses (also removed from excerpts), name, contact details, country or CV. Results with addresses, placeholders, unknown links, unknown evidence, another task id or extra fields are rejected. Claude Code runs it with no tools and at most three turns. Cowork gets the task and result schemas. | `tests/test_claude_drafts.py` | [x] |
| 5.6 | Tracking and analytics | Timeline entries for applications, messages, replies, interviews and notes, only in the past, with status changes. Follow-up reminders that are only shown, never sent. Tracker list with overdue reminders; funnel per campaign and source, weekly counts and draft counts; demo data left out unless asked; removing the demo removes its drafts and list entries. | `tests/test_tracking.py` | [x] |
| 5.7 | Migration | New columns and the `email_writer` agent value upgrade and downgrade cleanly; every enum CHECK constraint matches the models. | `tests/test_migrations.py` | [x] |
| 5.8 | Frontend | Outreach section on the prospect page, Drafts list and editor, Tracker, Analytics, outreach rules and do-not-contact list in Settings, signature and postal address in Profile, draft runs on the run page. | `npm test` (`Phase5.test.tsx`, 33 tests), `npm run build`, manual browser run with the demo data | [x] |
| 5.9 | Docs | [OUTREACH.md](OUTREACH.md) with the rules, sources and a "not legal advice" notice; README, ARCHITECTURE, PRIVACY and ROADMAP updated. | Files present | [x] |

Backend: 383 tests pass, ruff clean. Frontend: 33 tests pass, build succeeds.

### Fixed during the browser run

* The app page (`index.html`) is now sent with `Cache-Control: no-cache`, so a browser
  never keeps showing an older build after an update (`tests/test_security.py`).
* Template wording, rule editing in place, entry types on the timeline.

### Not verified in Phase 5

* The default rules were read from official pages on 2026-12-21. Some official sites could
  not be read by the research tools (the UK ICO, CRTC, ACMA, the Irish Statute Book, the
  Dutch data protection authority, some Garante pages), so those rules rest on the other
  sources listed, and Belgium's economy ministry page was not read. They are not legal
  advice.
* No real Claude session wrote a draft yet: the Email Writer was tested with fixed results
  and a fake CLI.
* `.eml` files were checked by parsing them, not by opening them in Outlook, Thunderbird or
  Apple Mail.
* Optional mailbox integrations (creating drafts in Gmail or Outlook) are not built.

## Security review before the first public release (2026-12-16)

Three independent reviews covered the network and parsing code, the local API and files,
and the frontend, repository and dependencies. No critical or high findings. Everything
below was fixed and has a regression test.

| Finding | Fix | Check |
|---|---|---|
| Slow regular expressions on hostile input (robots.txt rules, email extraction, result parsing, log redaction, CV snippets) | Linear robots.txt matcher, bounded patterns, plain string search for result code blocks, input capped before slow steps | timing tests in `test_robots_and_parsing.py`, `test_result_parsing.py`, `test_logging.py`, `test_cv_extraction.py` |
| CV parsing blocked the server; PDF bombs | Upload runs in a worker thread; pypdf replaces PyMuPDF (AGPL) with 10 MB stream caps and no external decoder | `test_cv_upload.py` |
| Vite dev origin trusted in normal use | Only with `PROSPECTAI_DEV=1` | `test_security.py` |
| Profile deletion left data behind | Runs, task files and result files deleted; `secure_delete` and compaction | `test_profile_api.py` |
| Claude Code agent isolation | More denied hosts, per-user temp folder on Linux, every start counts toward the daily cap | `test_claude_runner.py` |
| Planted Claude Code settings in the exchange folder | Unknown `.claude/`, `.mcp.json` and `CLAUDE.local.md` files moved to quarantine at start | `test_exchange_files.py` |
| Unknown Hunter balance let calls through; two checks could both spend the last free credit | Unknown balance blocks the call; one lock per provider around check and call | `test_providers.py` |
| Unexpected parser and URL errors became HTTP 500; no total time limit; IPv6 translation prefixes | Mapped to blocked-URL errors, overall deadline, charset allowlist, embedded IPv4 checked | `test_http_client.py`, `test_robots_and_parsing.py` |
| Privacy audit skipped non-ASCII file names and UTF-16 files, missed national phone formats | NUL-separated paths, UTF-16 decoding, more patterns and file types, lockfile check | `test_privacy_audit.py` |
| CI supply chain | Actions pinned by SHA, no stored token, fixed gitleaks checksum, `npm audit` and `pip-audit` jobs, Dependabot | CI on GitHub |

Backend: 308 tests pass, ruff clean. Frontend: 18 tests pass, build succeeds.
`npm audit` and `pip-audit`: no known vulnerabilities. Remaining risks are listed under
"Known limitations" in [SECURITY.md](../SECURITY.md).
